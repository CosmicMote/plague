"""Metapopulation tests: mixing operator (spec 7.5), 12.6 (isolation/spread), 12.7 (air)."""

from __future__ import annotations

import dataclasses
import time

import numpy as np
import pytest
import scipy.sparse as sp
from helpers import quiet_scenario

from plague.data.synthetic import synthetic_bundle
from plague.engine.mobility import TimeAllocationMixing, mixing_from_bundle
from plague.engine.seir_meta import SeirMetaEngine
from plague.scenario import Scenario


def _distances_km(bundle, i):
    xy = np.array([c.centroid for c in bundle.counties])
    return np.linalg.norm(xy - xy[i], axis=1)


def test_mixing_rows_sum_to_one_and_adjoint(bundle):
    m = mixing_from_bundle(Scenario(), bundle)
    rng = np.random.default_rng(0)
    c = bundle.n_counties
    x, y = rng.random((c, 3)), rng.random((c, 3))
    for o_c, o_a, d_a in [
        (np.ones(c), np.ones(c), np.ones(c)),
        (rng.uniform(0, 1, c), rng.uniform(0, 1, c), rng.uniform(0, 1, c)),
    ]:
        m.set_factors(o_c, o_a, d_a)
        assert np.allclose(m.apply(np.ones((c, 1))), 1.0, atol=1e-12)
        assert (m.apply(x) * y).sum() == pytest.approx((x * m.apply_transpose(y)).sum(), rel=1e-12)
        assert m.diag.min() >= 0.5


@pytest.mark.parametrize("fraction, scale", [(0.3, 1.0), (0.5, 10.0)])
def test_diagonal_at_least_half(bundle, fraction, scale):
    sc = Scenario()
    sc.mobility.commute_time_fraction = fraction
    sc.mobility.air_travel_scale = scale
    m = mixing_from_bundle(sc, bundle)
    assert m.baseline_diagonal().min() >= 0.5 - 1e-12


def test_factored_air_matches_explicit_formula():
    """Small bundle: factored T equals the explicitly computed matrix."""
    rng = np.random.default_rng(4)
    c, p = 6, 3
    pop = rng.uniform(1e4, 1e6, size=(c, 5))
    commute = sp.csr_matrix(rng.uniform(0, 1000, size=(c, c)) * (1 - np.eye(c)))
    w = rng.uniform(0, 1, size=(c, p))
    w /= w.sum(axis=1, keepdims=True)
    od = rng.uniform(1e4, 1e6, size=(p, p))
    np.fill_diagonal(od, 0)
    m = TimeAllocationMixing(
        pop.sum(axis=1), commute, sp.csr_matrix(w), od, 3e7,
        commute_time_fraction=0.3, air_trip_duration_days=4, air_travel_scale=1.0,
    )  # fmt: skip
    n = pop.sum(axis=1)
    alloc = (n[:, None] * w) / (n[:, None] * w).sum(axis=0)  # (C, P), columns sum to 1
    flow = 3e7 / 365 * alloc @ (od / od.sum()) @ alloc.T  # one-way trips/day i -> j
    t_air = 0.5 * flow * 4 / n[:, None]
    np.fill_diagonal(t_air, 0)
    t_com = commute.toarray() * 0.3 / n[:, None]
    t = t_air + t_com
    t[np.diag_indices(c)] = 1 - t.sum(axis=1)
    assert np.allclose(m.dense(), t, atol=1e-14)
    d = rng.uniform(0.2, 1, c)
    o = rng.uniform(0.2, 1, c)
    m.set_factors(o, o, d)
    t2 = o[:, None] * t_com + o[:, None] * t_air * d[None, :]
    t2[np.diag_indices(c)] = 1 - t2.sum(axis=1)
    assert np.allclose(m.dense(), t2, atol=1e-14)


@pytest.mark.parametrize("deterministic", [False, True])
def test_no_mobility_outbreak_stays_in_seed_county(bundle, deterministic):
    sc = quiet_scenario(deterministic=deterministic, seed=11)
    sc.mobility.commute_time_fraction = 0.0
    sc.mobility.air_travel_scale = 0.0
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    for _ in range(120):
        eng.step()
    infected = eng.cum_infections.sum(axis=1)
    assert infected[eng.seed_county] > 100
    others = np.delete(infected, eng.seed_county)
    assert np.all(others == 0.0)


def test_commuting_spreads_to_neighbors(bundle):
    sc = quiet_scenario(deterministic=False, seed=21)
    sc.mobility.air_travel_scale = 0.0
    sc.population.seed_county_fips = "17031"  # Cook County, IL
    sc.population.seed_county_mode = "fips"
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    for _ in range(60):
        eng.step()
    infected = eng.cum_infections.sum(axis=1) >= 1
    dist = _distances_km(bundle, eng.seed_county)
    neighbors = (dist > 0) & (dist < 100)
    far = dist > 1500
    assert infected[neighbors].sum() >= 3
    assert infected[far].sum() < infected[neighbors].sum() * 50  # spread is mostly local


def _neighbors_only(bundle, max_km=150.0):
    """Copy of the bundle whose commuting keeps only pairs closer than ``max_km``."""
    xy = np.array([c.centroid for c in bundle.counties])
    coo = bundle.commute.tocoo()
    keep = np.linalg.norm(xy[coo.row] - xy[coo.col], axis=1) < max_km
    commute = sp.csr_matrix(
        (coo.data[keep], (coo.row[keep], coo.col[keep])), shape=bundle.commute.shape
    )
    return dataclasses.replace(bundle, commute=commute)


def _first_infection_day(bundle, days, commute, air, seed_fips="53033"):
    sc = quiet_scenario(deterministic=True, seed=3)
    sc.mobility.commute_time_fraction = commute
    sc.mobility.air_travel_scale = air
    sc.population.seed_county_fips = seed_fips  # King County, WA (SEA)
    sc.population.seed_county_mode = "fips"
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    first = np.full(bundle.n_counties, np.inf)
    for d in range(1, days + 1):
        eng.step()
        hit = (eng.cum_infections.sum(axis=1) >= 1) & np.isinf(first)  # decisions #7
        first[hit] = d
    return first, _distances_km(bundle, eng.seed_county)


def test_air_travel_seeds_distant_counties_first_near_airports(bundle):
    """Spec 12.7: commuting off, air on -> far counties infected well before neighbors-only
    diffusion (short-range commuting only) could reach them; the first ones sit near airports."""
    days = 45
    first_air, dist = _first_infection_day(bundle, days, commute=0.0, air=1.0)
    first_local, _ = _first_infection_day(_neighbors_only(bundle), days, commute=0.3, air=0.0)
    far = dist > 1500
    assert np.isfinite(first_air[far]).sum() >= 5
    assert np.isfinite(first_local[far]).sum() == 0
    # The first far counties reached by air sit near major airports.
    far_hits = np.flatnonzero(far & np.isfinite(first_air))
    earliest = far_hits[np.argsort(first_air[far_hits], kind="stable")[:20]]
    xy = np.array([c.centroid for c in bundle.counties])
    ap_xy = xy[[a["county_index"] for a in bundle.airports[:50]]]
    near = [np.min(np.linalg.norm(ap_xy - xy[i], axis=1)) < 100 for i in earliest]
    assert np.mean(near) >= 0.8


def test_step_time_full_bundle(bundle):
    """Spec 11: median step <= 20 ms on the full dataset (stochastic mode)."""
    sc = quiet_scenario(deterministic=False, seed=5)
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    for _ in range(100):  # get into the growth phase
        eng.step()
    times = []
    for _ in range(30):
        t0 = time.perf_counter()
        eng.step()
        times.append(time.perf_counter() - t0)
    assert np.median(times) < 0.020


def test_synthetic_bundle_without_mobility_is_identity():
    b = synthetic_bundle(np.full((3, 5), 1000.0), np.ones((5, 5)))
    m = mixing_from_bundle(Scenario(), b)
    assert np.allclose(m.dense(), np.eye(3))
