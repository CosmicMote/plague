"""Interventions, hospital, behaviour: spec tests 12.9–12.13 plus engine-level checks."""

from __future__ import annotations

import itertools

import numpy as np
import pytest
import scipy.sparse as sp
from helpers import quiet_scenario

from plague.data.synthetic import synthetic_bundle
from plague.engine.base import InterventionRecord
from plague.engine.behavior import Behavior
from plague.engine.interventions import (
    Combiner,
    InterventionError,
    allocate_doses,
    strength,
    validate,
)
from plague.engine.seir_meta import H_, SeirMetaEngine
from plague.presets import preset_pathogen
from plague.scenario import Scenario

_ids = itertools.count()


def rec(type_, scope="national", ramp=None, **params):
    return InterventionRecord(
        id=f"i{next(_ids)}", type=type_, scope=scope, params=params, ramp_days=ramp, started_tick=0
    )


def multi_state_bundle():
    rng = np.random.default_rng(5)
    c = 8
    pop = rng.uniform(2e4, 2e5, size=(c, 5))
    commute = sp.csr_matrix(rng.uniform(0, 500, (c, c)) * (1 - np.eye(c)))
    return synthetic_bundle(
        pop, rng.uniform(0.5, 4, (5, 5)), state_of=["01"] * 4 + ["02"] * 4, commute=commute
    )


# ------------------------------------------------------------------ 12.10 ramps and combination


def test_ramp_linear_up_and_down():
    r = InterventionRecord("x", "distancing", "national", {}, 4.0, started_tick=10)
    assert [strength(r, t) for t in range(9, 16)] == [0, 0.25, 0.5, 0.75, 1, 1, 1]
    r.ended_tick = 20
    assert [strength(r, t) for t in range(19, 25)] == [1, 0.75, 0.5, 0.25, 0, 0]
    instant = InterventionRecord("y", "distancing", "national", {}, 0.0, started_tick=3)
    assert strength(instant, 3) == 1.0
    instant.ended_tick = 5
    assert strength(instant, 4) == 1.0 and strength(instant, 5) == 0.0


def test_overlapping_scopes_combine_independently():
    county_state = np.array([0, 0, 1, 1])
    comb = Combiner(county_state, ["01", "02"], public_trust=0.7)
    recs = []
    for scope, r in [("national", 0.5), ("state:02", 0.4)]:
        params, ramp = validate(
            "distancing", scope, {"contact_reduction": r, "mobility_reduction": r}, 0, {"01", "02"}
        )
        recs.append(InterventionRecord(f"{scope}", "distancing", scope, params, ramp, 0))
    eff = comb.resolve(recs, 5, p_gamma=0.2)
    assert np.allclose(eff.contact_nominal, [0.5, 0.5, 0.7, 0.7])  # 1 - 0.5*0.6
    assert np.allclose(eff.mobility_nominal, [0.5, 0.5, 0.7, 0.7])


def test_travel_restriction_state_scope_scales_origin_and_destination():
    comb = Combiner(np.array([0, 1]), ["01", "02"], public_trust=0.7)
    params, ramp = validate(
        "travel_restriction", "state:02", {"air_reduction": 0.8}, 0, {"01", "02"}
    )
    eff = comb.resolve(
        [InterventionRecord("t", "travel_restriction", "state:02", params, ramp, 0)], 0, 0.2
    )
    assert np.allclose(eff.air_origin, [0, 0.8]) and np.allclose(eff.air_dest, [0, 0.8])
    params, ramp = validate(
        "travel_restriction", "national", {"air_reduction": 0.8}, 0, {"01", "02"}
    )
    eff = comb.resolve(
        [InterventionRecord("n", "travel_restriction", "national", params, ramp, 0)], 0, 0.2
    )
    assert np.allclose(eff.air_origin, [0.8, 0.8]) and np.allclose(eff.air_dest, [0, 0])


def test_validation_errors_are_field_level():
    with pytest.raises(InterventionError) as e:
        validate("distancing", "national", {"contact_reduction": 1.5, "bogus": 1}, None, {"01"})
    assert e.value.code == "validation"
    assert set(e.value.fields) == {"params.contact_reduction", "params.bogus"}
    with pytest.raises(InterventionError):
        validate("distancing", "state:99", {}, None, {"01"})
    with pytest.raises(InterventionError):
        validate("teleport", "national", {}, None, {"01"})
    params, ramp = validate("testing_isolation", "national", {}, None, {"01"})
    assert ramp == 7 and params["symptomatic_detection"] == 0.6


def test_dose_allocation_priorities():
    avail = np.array([[10.0, 10, 10, 10, 10]])
    assert allocate_doses(np.array([25.0]), avail, "oldest-first", True).tolist() == [
        [0, 0, 5, 10, 10]
    ]
    assert allocate_doses(np.array([25.0]), avail, "youngest-first", True).tolist() == [
        [10, 10, 5, 0, 0]
    ]
    assert allocate_doses(np.array([25.0]), avail, "proportional", False).tolist() == [[5.0] * 5]


# ------------------------------------------------------------------ 12.13 gating


def test_vaccination_and_treatment_gating():
    b = multi_state_bundle()
    sc = quiet_scenario(seed=1)
    sc.countermeasures.vaccine_available_day = 3
    sc.countermeasures.treatment_available_day = None
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    with pytest.raises(InterventionError) as e:
        eng.apply_intervention(rec("vaccination"))
    assert e.value.code == "not_available" and "day 3" in e.value.message
    with pytest.raises(InterventionError) as e:
        eng.apply_intervention(rec("treatment"))
    assert "not available" in e.value.message
    for _ in range(3):
        eng.step()
    eng.apply_intervention(rec("vaccination"))
    assert eng.interventions[0].started_tick == 3


def test_end_unknown_and_double_end():
    eng = SeirMetaEngine()
    eng.initialize(quiet_scenario(seed=1), multi_state_bundle())
    r = rec("distancing")
    eng.apply_intervention(r)
    eng.end_intervention(r.id)
    with pytest.raises(InterventionError):
        eng.end_intervention(r.id)
    with pytest.raises(InterventionError) as e:
        eng.end_intervention("nope")
    assert e.value.code == "not_found"


# ------------------------------------------------------------------ conservation, reproducibility


def _all_interventions_run(seed, deterministic=False, days=200):
    b = multi_state_bundle()
    sc = Scenario()
    sc.run.seed, sc.run.deterministic = seed, deterministic
    sc.pathogen = preset_pathogen("covid_like")
    sc.pathogen.immunity_duration_days = 120
    sc.pathogen.vaccine_immunity_days = 200
    sc.countermeasures.vaccine_available_day = 20
    sc.countermeasures.treatment_available_day = 10
    sc.population.initial_infected = 100
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    plan = {
        5: [rec("distancing", ramp=3), rec("testing_isolation", scope="state:02")],
        8: [rec("contact_tracing", scope="state:02"), rec("travel_restriction")],
        12: [rec("treatment"), rec("hospital_surge", scope="state:01")],
        25: [rec("vaccination", priority="proportional"), rec("vaccination", scope="state:01")],
    }
    ends = {60: 0, 90: 1}
    started = []
    for _ in range(days):
        for r in plan.get(eng.tick, []):
            r = InterventionRecord(
                f"{r.type}-{eng.tick}-{r.scope}", r.type, r.scope, r.params, r.ramp_days, 0
            )
            eng.apply_intervention(r)
            started.append(r.id)
        if eng.tick in ends:
            eng.end_intervention(started[ends[eng.tick]])
        eng.step()
        eng.check_invariants()
    return eng


@pytest.mark.parametrize("deterministic", [False, True])
def test_conservation_with_all_interventions(deterministic):
    eng = _all_interventions_run(9, deterministic)
    assert eng.cum_doses.sum() > 0
    assert (eng.cum_doses <= eng.uptake_cap + 1e-9).all()


def test_reproducible_with_intervention_log():
    a, b = _all_interventions_run(77), _all_interventions_run(77)
    assert np.array_equal(a.x, b.x)
    for k, v in a.national_series().items():
        assert np.array_equal(np.asarray(v), np.asarray(b.national_series()[k]))
    c = _all_interventions_run(78)
    assert not np.array_equal(a.x, c.x)


def test_tracing_requires_testing():
    eng = SeirMetaEngine()
    sc = quiet_scenario(seed=2)
    eng.initialize(sc, multi_state_bundle())
    eng.apply_intervention(rec("contact_tracing", ramp=0))
    for _ in range(30):
        eng.step()
    ctrl = eng._resolve_controls()
    assert np.all(ctrl.theta_a == 0)
    eng.apply_intervention(rec("testing_isolation", ramp=0))
    eng.step()
    ctrl = eng._resolve_controls()
    assert np.all(ctrl.theta_a > 0) and np.all(ctrl.theta_s > 0)


# ------------------------------------------------------------------ 12.11 hospital


def test_hospital_overflow_pooled_by_state():
    b = multi_state_bundle()
    sc = quiet_scenario(seed=1)
    sc.health_system.hospital_beds_available_per_1000 = 1.0
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    cap = eng._hospital_capacity(np.zeros(2))
    eng.x[H_, 0, 2] = 2 * cap[0]  # one county of state 01 holds twice the state's capacity
    eng.x[2:, :, :] = np.maximum(eng.x[2:, :, :], 0)
    ctrl = eng._resolve_controls()
    d = eng.params.d
    # Overflow applies to every county in state 01 (pooled), none in state 02.
    assert np.allclose(ctrl.d_eff[:4], d * (1 + (2.0 - 1) * 0.5))
    assert np.allclose(ctrl.d_eff[4:], d)


def test_low_capacity_increases_deaths(bundle):
    deaths = {}
    for beds in (0.05, 20.0):
        sc = quiet_scenario(deterministic=True, seed=4)
        sc.pathogen = preset_pathogen("severe_respiratory")
        sc.health_system.hospital_beds_available_per_1000 = beds
        eng = SeirMetaEngine()
        eng.initialize(sc, bundle)
        for _ in range(300):
            eng.step()
        deaths[beds] = eng.x[7 - 1].sum()  # D
    assert deaths[0.05] > deaths[20.0] * 1.2


# ------------------------------------------------------------------ 12.12 public response


def _severe_run(bundle, vmax, days=400):
    sc = Scenario()
    sc.run.seed, sc.run.deterministic = 6, True
    sc.pathogen = preset_pathogen("severe_respiratory")
    sc.response.voluntary_max_reduction = vmax
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    for _ in range(days):
        eng.step()
    return np.asarray(eng.national_series()["mean_contact_multiplier"])


def test_public_response_falls_and_recovers(bundle):
    mult = _severe_run(bundle, 0.45)
    low = int(np.argmin(mult))
    assert mult[low] < 0.8
    assert mult[-1] > mult[low] + 0.15  # recovers as risk falls and fatigue sets in
    assert np.all(_severe_run(bundle, 0.0, days=150) == 1.0)


def test_fatigue_erodes_voluntary_reduction_at_constant_risk():
    b = multi_state_bundle()
    beh = Behavior(Scenario().response, b.state_membership, b.county_state_index)
    c = b.n_counties
    living = b.county_pop
    h = living * 100 / 1e5  # constant severity signal: 100 hospitalized per 100k
    v = [beh.update(h, np.zeros(c), living, np.zeros(c)).v_eff.mean() for _ in range(365)]
    peak = int(np.argmax(v))
    assert v[-1] < 0.8 * v[peak]


def test_mandate_compliance_decays_and_recovers():
    b = multi_state_bundle()
    cfg = Scenario().response
    beh = Behavior(cfg, b.state_membership, b.county_state_index)
    c = b.n_counties
    z = np.zeros(c)
    living = b.county_pop
    mandate = np.full(c, 0.5)
    kappa = [beh.update(z, z, living, mandate).kappa.mean() for _ in range(300)]
    assert kappa[0] == pytest.approx(cfg.public_trust, rel=0.02)
    assert kappa[-1] < 0.6 * kappa[0]
    for _ in range(300):  # mandate lifted: fatigue recovers
        beh.update(z, z, living, z)
    k_again = beh.update(z, z, living, mandate).kappa.mean()
    assert k_again > 0.95 * kappa[0]


# ------------------------------------------------------------------ 12.9 monotonicity


def _outcome(bundle, interventions, days=365, response=None, **cm):
    sc = Scenario()
    sc.run.seed, sc.run.deterministic = 8, True
    sc.pathogen = preset_pathogen("covid_like")
    sc.population.seed_county_fips = "06037"  # Los Angeles County
    sc.population.seed_county_mode = "fips"
    for k, v in cm.items():
        setattr(sc.countermeasures, k, v)
    for k, v in (response or {}).items():
        setattr(sc.response, k, v)
    eng = SeirMetaEngine()
    eng.initialize(sc, bundle)
    for _ in range(days):
        for day, r in interventions:
            if eng.tick == day:
                eng.apply_intervention(
                    InterventionRecord(
                        f"m{next(_ids)}", r.type, r.scope, dict(r.params), r.ramp_days, 0
                    )
                )
        eng.step()
    s = eng.national_series()
    first_day = np.where(eng.cum_infections.sum(axis=1) >= 1, 1, 0).sum()
    return {
        "peak": float(np.max(s["active_infections"])),
        "deaths": float(s["D"][-1]),
        "counties_reached": int(first_day),
        "series": s,
    }


@pytest.mark.parametrize(
    "weaker, stronger",
    [
        (
            [(30, rec("distancing", contact_reduction=0.3))],
            [(30, rec("distancing", contact_reduction=0.6))],
        ),
        ([(120, rec("distancing"))], [(60, rec("distancing"))]),
        (
            [(30, rec("testing_isolation", symptomatic_detection=0.3))],
            [(30, rec("testing_isolation", symptomatic_detection=0.8))],
        ),
    ],
    ids=["distancing-strength", "distancing-timing", "testing-strength"],
)
def test_monotonicity_peak_and_deaths(bundle, weaker, stronger):
    # Mandate fatigue is off here: with it on, an earlier mandate can have worn off by the
    # time of the peak and do (slightly) worse than a later one -- a modelled effect, not a bug
    # (see docs/decisions.md). Voluntary response stays on.
    response = {"mandate_fatigue_strength": 0.0}
    w = _outcome(bundle, weaker, response=response, days=500)
    s = _outcome(bundle, stronger, response=response, days=500)
    assert s["peak"] <= w["peak"]
    assert s["deaths"] <= w["deaths"]


def test_monotonicity_travel_restriction_delays_spread(bundle):
    none = _outcome(bundle, [], days=40)
    restricted = _outcome(
        bundle, [(0, rec("travel_restriction", ramp=0, air_reduction=0.95))], days=40
    )
    assert restricted["counties_reached"] <= none["counties_reached"]
    assert restricted["series"]["active_infections"][-1] <= none["series"]["active_infections"][-1]


def test_monotonicity_vaccination(bundle):
    low = _outcome(
        bundle, [(40, rec("vaccination", doses_per_100k_per_day=100))], vaccine_available_day=40
    )
    high = _outcome(
        bundle, [(40, rec("vaccination", doses_per_100k_per_day=800))], vaccine_available_day=40
    )
    assert high["peak"] <= low["peak"]
    assert high["deaths"] <= low["deaths"]
