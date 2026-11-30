"""Bundle sanity tests (spec 6.2/6.3): counts, alignment, row sums, geometry sizes."""

from __future__ import annotations

import json

import numpy as np

from plague.data.contact import aggregate, make_reciprocal, reciprocity_error

EXPECTED_COUNTIES = 3108  # 48 states + DC, 2020 county definitions (CT: 8 counties)


def test_county_count_and_uniqueness(bundle):
    assert bundle.n_counties == EXPECTED_COUNTIES
    assert bundle.meta["county_count"] == EXPECTED_COUNTIES
    fips = [c.fips for c in bundle.counties]
    assert len(set(fips)) == len(fips)
    assert [c.index for c in bundle.counties] == list(range(EXPECTED_COUNTIES))
    assert fips == sorted(fips)
    assert len(bundle.states) == 49
    assert {c.state_fips for c in bundle.counties} == {s.fips for s in bundle.states}
    ct = [c for c in bundle.counties if c.state_fips == "09"]
    assert len(ct) == 8


def test_population(bundle):
    pop = bundle.population
    assert pop.shape == (EXPECTED_COUNTIES, 5)
    assert (pop >= 0).all()
    assert (pop.sum(axis=1) > 0).all()
    assert 3.2e8 < pop.sum() < 3.4e8


def test_geometry_alignment_and_size(bundle):
    path = bundle.geojson_path("counties")
    assert path.stat().st_size < 6_000_000
    fc = json.loads(path.read_text())
    ids = [f["id"] for f in fc["features"]]
    assert ids == [c.fips for c in bundle.counties]
    assert [f["properties"]["index"] for f in fc["features"]] == list(range(EXPECTED_COUNTIES))
    sfc = json.loads(bundle.geojson_path("states").read_text())
    assert len(sfc["features"]) == 49


def test_commute_matrix(bundle):
    m = bundle.commute
    assert m.shape == (EXPECTED_COUNTIES, EXPECTED_COUNTIES)
    assert m.diagonal().sum() == 0
    assert m.data.min() > 0
    out_frac = np.asarray(m.sum(axis=1)).ravel() / bundle.county_pop
    assert out_frac.max() < 1.0


def test_air_inputs(bundle):
    p = len(bundle.airports)
    assert bundle.air_od.shape == (p, p)
    assert np.all(np.diag(bundle.air_od) == 0)
    assert (bundle.air_od >= 0).all()
    w = bundle.county_airport_weights
    assert w.shape == (EXPECTED_COUNTIES, p)
    rows = np.asarray(w.sum(axis=1)).ravel()
    assert (rows <= 1 + 1e-6).all()
    assert (rows > 0).all()  # every county participates at least a little (remote taper)
    assert all(0 <= a["county_index"] < EXPECTED_COUNTIES for a in bundle.airports)
    assert bundle.meta["air_travel_method"] in ("od_survey", "gravity_fallback")


def test_contact_matrix_reciprocal(bundle):
    c = bundle.contact
    assert c.shape == (5, 5)
    assert (c > 0).all()
    n = np.array(bundle.contact_meta["group_population_weights"])
    assert reciprocity_error(c, n) < 1e-9


def test_aggregation_preserves_reciprocity():
    """Spec test 12.2 on synthetic data: reciprocal fine matrix -> reciprocal aggregate."""
    rng = np.random.default_rng(1)
    k = 16
    c_fine = rng.uniform(0.1, 5, size=(k, k))
    membership = np.zeros((k, 5))
    groups = [0, 0, 0, (0, 1), 1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, (3, 4)]
    for band, g in enumerate(groups):
        if isinstance(g, tuple):
            share = rng.uniform(0.2, 0.8)
            pop = rng.uniform(1e6, 2e7)
            membership[band, g[0]], membership[band, g[1]] = pop * share, pop * (1 - share)
        else:
            membership[band, g] = rng.uniform(1e6, 2e7)
    n = membership.sum(axis=1)
    assert reciprocity_error(c_fine, n) > 0.01
    rec = make_reciprocal(c_fine, n)
    assert reciprocity_error(rec, n) < 1e-12
    agg = aggregate(rec, membership)
    assert reciprocity_error(agg, membership.sum(axis=0)) < 1e-12
    # Total contacts are preserved by aggregation.
    assert np.isclose((agg * membership.sum(axis=0)[:, None]).sum(), (rec * n[:, None]).sum())
