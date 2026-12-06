"""Single-population engine tests: spec 12.3 (conservation), 12.4 (final size), 12.5 (ODE),
12.8 (reproducibility)."""

from __future__ import annotations

import numpy as np
import pytest
from helpers import homogeneous_scenario, quiet_scenario, run, single_county_bundle
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from plague.data.synthetic import synthetic_bundle
from plague.engine.seir_meta import IA_, IS_, SeirMetaEngine
from plague.presets import preset_pathogen


@pytest.mark.parametrize("deterministic", [False, True])
def test_conservation_365_days(deterministic):
    rng = np.random.default_rng(3)
    pop = rng.integers(1000, 200000, size=(6, 5)).astype(float)
    b = synthetic_bundle(pop, rng.uniform(0.5, 5, (5, 5)))
    sc = quiet_scenario(deterministic=deterministic, seed=42)
    sc.pathogen = preset_pathogen("severe_respiratory")
    sc.pathogen.immunity_duration_days = 90  # exercise waning
    sc.population.initial_immune_fraction = 0.1
    sc.population.initial_infected = 50
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    eng.check_invariants()
    run(eng, 365, check=True)
    assert eng.x[3:].sum() > 0  # something happened


def final_size(r0: float) -> float:
    return brentq(lambda z: z - (1 - np.exp(-r0 * z)), 1e-6, 1.0)


@pytest.mark.parametrize("r0, expected", [(2.0, 0.797), (1.5, 0.583)])
def test_homogeneous_final_size(r0, expected):
    assert final_size(r0) == pytest.approx(expected, abs=1e-3)
    eng = SeirMetaEngine()
    eng.initialize(homogeneous_scenario(r0), single_county_bundle(1e7))
    run(eng, 1500)
    z = eng.cum_infections.sum() / 1e7
    assert z == pytest.approx(final_size(r0), rel=0.02)


def test_ode_agreement():
    """Deterministic daily model vs continuous SEIR (solve_ivp), spec 12.5.

    Why they differ: the daily model is a forward-Euler discretisation (1-day step) of the
    compartment flows, with geometric residence times whose means equal the configured
    durations (p = 1/duration) and an exact per-day infection probability 1 - exp(-lambda).
    Means match the ODE, but the discrete generation-time distribution is narrower, so the
    exponential growth rate is ~6% lower (0.1217 vs 0.1294 /day for 4 d / 5 d at R0 = 2.5).
    Integrated over ~ln(N/I0) e-foldings this delays the epidemic by a roughly constant ~6
    days, independent of duration scale. The epidemic *shape* agrees closely.

    Tolerances: after aligning both curves at the day cumulative infections reach 1% of the
    population, peak timing within 2 days and peak size within 5%; the unaligned delay is
    bounded at 8 days; final sizes agree within 1%.
    """
    r0, inc, inf, n = 2.5, 4.0, 5.0, 1e7
    sc = homogeneous_scenario(r0)
    sc.pathogen.incubation_days = inc
    sc.pathogen.infectious_days = inf
    eng = SeirMetaEngine()
    eng.initialize(sc, single_county_bundle(n))
    days = 400
    infectious, cum = [0.0], [10.0]
    for _ in range(days):
        eng.step()
        infectious.append(eng.x[IA_].sum() + eng.x[IS_].sum())
        cum.append(eng.cum_infections.sum())
    infectious, cum = np.array(infectious), np.array(cum)

    beta = r0 / inf
    sigma, gamma = 1 / inc, 1 / inf

    def rhs(_t, y):
        s, e, i, _r = y
        f = beta * s * i / n
        return [-f, f - sigma * e, sigma * e - gamma * i, gamma * i]

    t_eval = np.arange(0, days + 0.05, 0.05)
    sol = solve_ivp(rhs, (0, days), [n - 10, 10, 0, 0], t_eval=t_eval, rtol=1e-10, atol=1e-8)
    ode_i, ode_cum = sol.y[2], n - sol.y[0]

    t1_disc = np.interp(0.01 * n, cum, np.arange(days + 1))
    t1_ode = np.interp(0.01 * n, ode_cum, t_eval)
    peak_disc = int(np.argmax(infectious)) - t1_disc
    peak_ode = t_eval[np.argmax(ode_i)] - t1_ode
    assert abs(peak_disc - peak_ode) <= 2
    assert infectious.max() == pytest.approx(ode_i.max(), rel=0.05)
    assert 0 <= t1_disc - t1_ode <= 8
    assert cum[-1] == pytest.approx(ode_cum[-1], rel=0.01)


def _stochastic_engine(seed: int):
    rng = np.random.default_rng(0)
    pop = rng.integers(5000, 100000, size=(4, 5)).astype(float)
    b = synthetic_bundle(pop, np.full((5, 5), 2.0))
    sc = quiet_scenario(deterministic=False, seed=seed)
    sc.population.seed_county_mode = "random_uniform"
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    return eng


def test_reproducibility_same_seed():
    a, b = _stochastic_engine(123), _stochastic_engine(123)
    for _ in range(150):
        a.step()
        b.step()
        assert np.array_equal(a.x, b.x)
    sa, sb = a.national_series(), b.national_series()
    for k in sa:
        assert np.array_equal(np.asarray(sa[k]), np.asarray(sb[k]))


def test_different_seeds_differ():
    a, b = _stochastic_engine(1), _stochastic_engine(2)
    run(a, 60)
    run(b, 60)
    assert not np.array_equal(a.x, b.x)


def test_seed_county_is_pure_function_of_seed(bundle):
    sc = quiet_scenario(seed=0)
    picks = {}
    for seed in range(20):
        sc.run.seed = seed
        e1, e2 = SeirMetaEngine(), SeirMetaEngine()
        e1.initialize(sc, bundle)
        e2.initialize(sc, bundle)
        assert e1.seed_county == e2.seed_county
        picks[seed] = e1.seed_county
    assert len(set(picks.values())) > 10


def test_null_seed_is_resolved_and_reported():
    sc = quiet_scenario(seed=None)
    eng = SeirMetaEngine()
    info = eng.initialize(sc, single_county_bundle())
    assert 0 <= info.resolved_seed < 2**63


def test_age_breakdown_sums_to_totals():
    """Per-age national/state series add up to the aggregate fields, every day."""
    from plague.engine.base import AGE_FIELDS, age_key

    rng = np.random.default_rng(5)
    pop = rng.integers(1000, 200000, size=(6, 5)).astype(float)
    b = synthetic_bundle(
        pop, rng.uniform(0.5, 5, (5, 5)), state_of=["01", "01", "01", "02", "02", "02"]
    )
    sc = quiet_scenario(deterministic=False, seed=7)
    sc.pathogen = preset_pathogen("severe_respiratory")
    sc.population.initial_infected = 50
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    run(eng, 120)

    def total(s, f):
        return sum(np.asarray(s[age_key(f, a)]) for a in range(5))

    pairs = {
        "active_infections": "active_infections",
        "hospitalized": "H",
        "new_infections": "new_infections",
        "new_hospitalizations": "new_hospitalizations",
        "new_deaths": "new_deaths",
        "cumulative_deaths": "D",
    }
    for s, pop_total in [
        (eng.national_series(), pop.sum()),
        (eng.state_series("02"), pop[3:].sum()),
    ]:
        assert all(age_key(f, a) in s for f in AGE_FIELDS for a in range(5))
        for age_f, agg_f in pairs.items():
            np.testing.assert_allclose(total(s, age_f), s[agg_f], rtol=1e-6, atol=1e-3)
        np.testing.assert_allclose(
            total(s, "immune"), np.asarray(s["R"]) + np.asarray(s["V"]), rtol=1e-6, atol=1e-3
        )
        np.testing.assert_allclose(total(s, "population")[0], pop_total)
        cum = total(s, "cumulative_infections")
        assert cum[-1] == pytest.approx(cum[0] + np.sum(s["new_infections"][1:]), rel=1e-6)
        assert np.all(np.diff(cum) >= 0)
    assert eng.national_series()["active_infections"][60] > 0  # the epidemic actually ran

    # Reconnect path: the latest point carries the same per-age values as the series.
    cur = eng.current_result()
    nat = eng.national_series()
    assert cur.national[age_key("new_deaths", 4)] == pytest.approx(
        nat[age_key("new_deaths", 4)][-1]
    )
    assert cur.states_by_age is not None and cur.states_by_age.shape == (2, len(AGE_FIELDS), 5)


def test_map_replay_matches_live_frames():
    """county_metrics_at(day) rebuilds what the live map showed that day; peaks track the max."""
    from plague.engine.seir_meta import map_range_stat

    rng = np.random.default_rng(11)
    pop = rng.integers(1000, 200000, size=(8, 5)).astype(float)
    b = synthetic_bundle(pop, rng.uniform(0.5, 5, (5, 5)))
    sc = quiet_scenario(deterministic=False, seed=3)
    sc.pathogen = preset_pathogen("severe_respiratory")
    sc.pathogen.immunity_duration_days = 60
    sc.population.initial_infected = 50
    eng = SeirMetaEngine()
    eng.initialize(sc, b)
    live = {0: eng.county_metrics()}
    for _ in range(90):
        r = eng.step()
        live[r.day] = r.county_metrics
    for day in [0, 3, 6, 7, 30, 90]:
        np.testing.assert_allclose(eng.county_metrics_at(day), live[day], rtol=1e-5, atol=1e-4)
    assert live[30][1].max() > 0  # the 7-day sum was exercised
    expected = np.max([map_range_stat(m) for m in live.values()], axis=0)
    np.testing.assert_allclose(eng.map_peaks, expected, rtol=1e-6)
    with pytest.raises(IndexError):
        eng.county_metrics_at(91)
