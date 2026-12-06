"""v1 engine: age-structured SEIR metapopulation model, one node per county, daily ticks.

State layout: ``x`` has shape ``(8, C, A)`` with compartments in ``COMPARTMENTS`` order. All flows
are computed from the start-of-day state and applied together (spec 7.6).
"""

from __future__ import annotations

import copy
import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from plague.data.bundle import Bundle
from plague.engine.base import (
    AGE_FIELDS,
    COUNTY_HISTORY_FIELDS,
    MAP_METRICS,
    POINT_FIELDS,
    STATE_POINT_FIELDS,
    CountySeries,
    InterventionRecord,
    RunInfo,
    Series,
    StepResult,
    age_key,
    age_point,
)
from plague.engine.behavior import Behavior
from plague.engine.history import DayBuffer
from plague.engine.hospital import effective_fatality, overflow_fraction, state_capacity
from plague.engine.interventions import (
    Combiner,
    InterventionError,
    allocate_doses,
    tracing_reduction,
    validate,
)
from plague.engine.mobility import Mixing, mixing_from_bundle
from plague.engine.params import (
    DerivedParams,
    derive,
    derived_stats,
    infectious_duration,
    ngm,
    spectral_radius,
)
from plague.engine.rng import Sampler, make_generators, resolve_seed
from plague.engine.rules import (
    ACTIVE,
    ARMED,
    DONE,
    MAX_RULES,
    Rule,
    build_rule,
    unit_scope,
)
from plague.scenario import Scenario, SeedCountyMode

COMPARTMENTS = ["S", "E", "Ia", "Is", "H", "R", "D", "V"]


def map_range_stat(metrics: NDArray[np.floating]) -> NDArray[np.float64]:
    """Per map metric (rows), the 99th percentile of the positive county values: the statistic
    the map's auto colour range uses (frontend colors.ts autoMax). 0 where no county is above 0."""
    out = np.zeros(len(metrics))
    for k, row in enumerate(metrics):
        pos = row[row > 0]
        if pos.size:
            out[k] = np.percentile(pos, 99, method="higher")
    return out


S_, E_, IA_, IS_, H_, R_, D_, V_ = range(8)


@dataclass
class Controls:
    """Per-tick control state resolved before the epidemic step (spec 7.6 step 1)."""

    m_c: NDArray[np.float64]  # (C,) contact multiplier
    theta_s: NDArray[np.float64]  # (C,) symptomatic isolation reduction
    theta_a: NDArray[np.float64]  # (C,) asymptomatic (screening + tracing) reduction
    theta_e: NDArray[np.float64]  # (C,) tracing reduction applied to E
    o_comm: NDArray[np.float64]  # (C,) commuting origin factor
    o_air: NDArray[np.float64]  # (C,) air origin factor
    d_air: NDArray[np.float64]  # (C,) air destination factor
    d_eff: NDArray[np.float64]  # (C, A) effective hospital fatality
    doses: NDArray[np.float64]  # (C, A) vaccine doses this tick
    hospital_capacity_state: NDArray[np.float64]  # (S,)
    perceived_risk: NDArray[np.float64]  # (C,)

    @classmethod
    def neutral(cls, c: int, a: int, n_states: int, d: NDArray[np.float64]) -> Controls:
        ones, zeros = np.ones(c), np.zeros(c)
        return cls(
            m_c=ones,
            theta_s=zeros,
            theta_a=zeros,
            theta_e=zeros,
            o_comm=ones,
            o_air=ones,
            d_air=ones,
            d_eff=np.broadcast_to(d, (c, a)).copy(),
            doses=np.zeros((c, a)),
            hospital_capacity_state=np.full(n_states, np.inf),
            perceived_risk=zeros,
        )


class SeirMetaEngine:
    """Implements :class:`plague.engine.base.Engine`."""

    def __init__(self, mixing_factory=None):
        self._mixing_factory = mixing_factory
        self._tick = 0

    # ------------------------------------------------------------------ setup

    def initialize(self, scenario: Scenario, bundle: Bundle) -> RunInfo:
        self.scenario = scenario
        self.bundle = bundle
        self.c = bundle.n_counties
        self.a = bundle.n_ages
        self.n_states = len(bundle.states)
        self.pop0 = bundle.population.copy()  # (C, A)
        self.county_pop0 = self.pop0.sum(axis=1)
        self.state_index = bundle.county_state_index
        self.state_m = bundle.state_membership  # (S, C)
        self.state_pop0 = self.state_m @ self.county_pop0
        self.state_pop_age0 = self.state_m @ self.pop0  # (S, A)
        self.contact = bundle.contact
        national_pop = self.pop0.sum(axis=0)
        self.params: DerivedParams = derive(scenario, self.contact, national_pop)
        self.deterministic = scenario.run.deterministic
        self.start_date = scenario.run.start_date

        self.resolved_seed = resolve_seed(scenario.run.seed)
        rng_county, rng_sim = make_generators(self.resolved_seed)
        self.sampler = Sampler(None if self.deterministic else rng_sim)
        self.seed_county = self._choose_seed_county(rng_county)

        self.mixing: Mixing = (
            self._mixing_factory(scenario, bundle)
            if self._mixing_factory is not None
            else mixing_from_bundle(scenario, bundle)
        )

        x = np.zeros((8, self.c, self.a))
        immune = np.rint(self.pop0 * scenario.population.initial_immune_fraction)
        x[R_] = immune
        x[S_] = self.pop0 - immune
        seed_alloc = self._seed_allocation(x[S_, self.seed_county])
        x[S_, self.seed_county] -= seed_alloc
        x[E_, self.seed_county] += seed_alloc
        self.x = x
        self.total0 = x.sum(axis=0).copy()

        self.cum_infections = np.zeros((self.c, self.a))
        self.cum_infections[self.seed_county] += seed_alloc
        self.cum_hospitalizations = np.zeros((self.c, self.a))
        self.cum_doses = np.zeros((self.c, self.a))
        self.new_inf_ring = np.zeros((7, self.c))  # trailing 7 days of new infections
        self.new_death_ring = np.zeros((7, self.c))  # trailing 7 days of new deaths
        self.last_new_symptomatic = np.zeros(self.c)

        self._interventions: list[InterventionRecord] = []
        self._rules: list[Rule] = []
        self.rules_version = 0  # bumped whenever a rule or its per-area state changes
        self._state_idx = {f: i for i, f in enumerate(self.bundle.state_fips_list)}
        self._init_controls()

        self._tick = 0
        self.outbreak_over = False
        self._outbreak_event_sent = False
        self._last_controls = Controls.neutral(self.c, self.a, self.n_states, self.params.d)
        self._last_controls.hospital_capacity_state = self._hospital_capacity(
            np.zeros(self.n_states)
        )
        self._last_flows = self._zero_flows()

        days = scenario.run.max_days + 1
        self.national_hist = DayBuffer((len(POINT_FIELDS),), capacity=days)
        self.state_hist = DayBuffer((self.n_states, len(STATE_POINT_FIELDS)), capacity=days)
        self.county_hist = DayBuffer(
            (len(COUNTY_HISTORY_FIELDS), self.c), dtype=np.float32, capacity=days
        )
        # Per map metric, the highest daily 99th percentile so far (see map_peaks).
        self.map_peaks = np.zeros(len(MAP_METRICS))
        k = len(AGE_FIELDS)
        self.national_age_hist = DayBuffer((k, self.a), capacity=days)
        self.state_age_hist = DayBuffer((self.n_states, k, self.a), dtype=np.float32, capacity=days)
        self._record()

        return RunInfo(
            resolved_seed=self.resolved_seed,
            seed_county_index=self.seed_county,
            derived_stats=derived_stats(scenario, national_pop),
            beta=self.params.beta,
        )

    def _choose_seed_county(self, rng: np.random.Generator) -> int:
        pop = self.scenario.population
        if pop.seed_county_mode == SeedCountyMode.fips:
            idx = self.bundle.fips_to_index.get(pop.seed_county_fips or "")
            if idx is None:
                raise ValueError(f"unknown seed_county_fips {pop.seed_county_fips!r}")
            return idx
        if pop.seed_county_mode == SeedCountyMode.random_uniform:
            return int(rng.integers(self.c))
        weights = self.county_pop0 / self.county_pop0.sum()
        return int(rng.choice(self.c, p=weights))

    def _seed_allocation(self, susceptible: NDArray[np.float64]) -> NDArray[np.float64]:
        """Split initial infections across ages by largest remainder (decisions #9)."""
        total = min(self.scenario.population.initial_infected, int(susceptible.sum()))
        share = susceptible / max(susceptible.sum(), 1.0)
        raw = share * total
        alloc = np.floor(raw)
        remainder = int(total - alloc.sum())
        if remainder > 0:
            order = np.argsort(-(raw - alloc), kind="stable")
            alloc[order[:remainder]] += 1
        return np.minimum(alloc, susceptible)

    def _init_controls(self) -> None:
        sc = self.scenario
        self.behavior = Behavior(sc.response, self.state_m, self.state_index)
        self.combiner = Combiner(
            self.state_index, self.bundle.state_fips_list, sc.response.public_trust
        )
        self.uptake_cap = (
            sc.countermeasures.vaccine_uptake_cap * sc.response.public_trust * self.pop0
        )
        self.dose_carry: dict[str, NDArray[np.float64]] = {}

    def _resolve_controls(self) -> Controls:
        """Spec 7.6 step 1: interventions, public response, hospital, vaccine allocation."""
        sc = self.scenario
        p = self.params
        x = self.x
        eff = self.combiner.resolve(self._interventions, self._tick, p.p_gamma)

        h_c = x[H_].sum(axis=1)
        living = (x.sum(axis=0) - x[D_]).sum(axis=1)
        deaths_7d = self.new_death_ring.mean(axis=0)
        beh = self.behavior.update(h_c, deaths_7d, living, eff.contact_nominal)

        m_c = (1 - eff.contact_nominal * beh.kappa) * (1 - beh.v_eff)
        vol_mob = sc.response.voluntary_mobility_factor * beh.v_eff
        o_comm = (1 - eff.mobility_nominal * beh.kappa) * (1 - vol_mob)
        o_air = (1 - eff.air_origin) * (1 - vol_mob)
        d_air = 1 - eff.air_dest

        theta_trace = tracing_reduction(eff, self.last_new_symptomatic, self.county_pop0)
        theta_a = 1 - (1 - eff.screening) * (1 - theta_trace)

        capacity = self._hospital_capacity(eff.surge_state)
        ofl = overflow_fraction(self.state_m @ h_c, capacity)
        d_eff = effective_fatality(
            p.d,
            ofl[self.state_index],
            sc.health_system.overflow_mortality_multiplier,
            eff.treatment,
            sc.countermeasures.treatment_efficacy,
        )
        return Controls(
            m_c=m_c,
            theta_s=eff.theta_s,
            theta_a=theta_a,
            theta_e=theta_trace,
            o_comm=o_comm,
            o_air=o_air,
            d_air=d_air,
            d_eff=d_eff,
            doses=self._allocate_vaccine(eff.vaccination),
            hospital_capacity_state=capacity,
            perceived_risk=beh.perceived_risk,
        )

    def _allocate_vaccine(self, programs) -> NDArray[np.float64]:
        doses = np.zeros((self.c, self.a))
        if not programs:
            return doses
        x = self.x
        pool = x[S_] + x[E_] + x[IA_] + x[R_]
        available = np.maximum(0.0, np.minimum(self.uptake_cap - self.cum_doses, pool))
        integer = not self.deterministic
        if integer:
            available = np.floor(available)
        for rec_id, mask, rate, priority in programs:
            budget = np.where(mask, rate * self.county_pop0 / 1e5, 0.0)
            if integer:  # deterministic fractional carry, no RNG use
                budget += self.dose_carry.get(rec_id, 0.0)
                whole = np.floor(budget)
                self.dose_carry[rec_id] = budget - whole
                budget = whole
            given = allocate_doses(budget, available, priority, integer)
            doses += given
            available -= given
        return doses

    def _hospital_capacity(self, surge: NDArray[np.float64]) -> NDArray[np.float64]:
        beds = self.scenario.health_system.hospital_beds_available_per_1000
        return state_capacity(self.state_pop0, beds, surge)

    # ------------------------------------------------------------------ step

    @property
    def tick(self) -> int:
        return self._tick

    @property
    def interventions(self) -> list[InterventionRecord]:
        return list(self._interventions)

    def step(self) -> StepResult:
        p = self.params
        x = self.x
        s, e, ia, is_, h, r, _d, v = x
        ctrl = self._resolve_controls()

        # 2. Infectious weight and living community population.
        w = (
            p.eps_e * (1 - ctrl.theta_e)[:, None] * e
            + p.rho_a * (1 - ctrl.theta_a)[:, None] * ia
            + (1 - ctrl.theta_s)[:, None] * is_
            + p.eps_h * h
        )
        n = s + e + ia + is_ + r + v

        # 3. Exposure aggregation through mixing (T^T applied to [N, W]).
        self.mixing.set_factors(ctrl.o_comm, ctrl.o_air, ctrl.d_air)
        occ = self.mixing.apply_transpose(np.hstack([n, w]))
        neff, ieff = occ[:, : self.a], occ[:, self.a :]
        with np.errstate(divide="ignore", invalid="ignore"):
            prev = np.where(neff > 0, ieff / neff, 0.0)

        # 4. Force of infection for residents: lambda = beta m_c T (prev C^T).
        lam = p.beta * ctrl.m_c[:, None] * self.mixing.apply(prev @ self.contact.T)
        p_inf = -np.expm1(-np.maximum(lam, 0.0))

        # 5. Transition draws in fixed order.
        sm = self.sampler
        e_out = sm.binomial(e, p.p_sigma)
        to_ia = sm.binomial(e_out, p.pa[None, :])
        to_is = e_out - to_ia
        ia_out = sm.binomial(ia, p.p_gamma)
        is_out = sm.binomial(is_, p.p_gamma)
        to_h = sm.binomial(is_out, p.h[None, :])
        is_rec = is_out - to_h
        h_out = sm.binomial(h, p.p_eta)
        to_d = sm.binomial(h_out, ctrl.d_eff)
        h_rec = h_out - to_d
        r_wane = sm.binomial(r, p.p_wane)
        v_wane = sm.binomial(v, p.p_wane_vaccine)
        new_e = sm.binomial(s, p_inf)
        pool = s + e + ia + r
        with np.errstate(divide="ignore", invalid="ignore"):
            frac_s = np.where(pool > 0, s / pool, 0.0)
        doses = np.minimum(ctrl.doses, pool)
        d_s = sm.binomial(doses, frac_s)
        vaccinated = sm.binomial(
            np.maximum(np.minimum(d_s, s - new_e), 0.0),
            self.scenario.countermeasures.vaccine_efficacy,
        )

        # 6. Apply flows.
        x[S_] += r_wane + v_wane - new_e - vaccinated
        x[E_] += new_e - e_out
        x[IA_] += to_ia - ia_out
        x[IS_] += to_is - is_out
        x[H_] += to_h - h_out
        x[R_] += ia_out + is_rec + h_rec - r_wane
        x[D_] += to_d
        x[V_] += vaccinated - v_wane
        if self.deterministic:
            np.maximum(x, 0.0, out=x)  # guard tiny negative rounding

        self.cum_infections += new_e
        self.cum_hospitalizations += to_h
        self.cum_doses += doses
        self.new_inf_ring = np.roll(self.new_inf_ring, 1, axis=0)
        self.new_inf_ring[0] = new_e.sum(axis=1)
        self.new_death_ring = np.roll(self.new_death_ring, 1, axis=0)
        self.new_death_ring[0] = to_d.sum(axis=1)
        self.last_new_symptomatic = to_is.sum(axis=1)

        self._tick += 1
        self._last_controls = ctrl
        self._last_flows = {"new_e": new_e, "to_h": to_h, "to_d": to_d, "doses": doses}
        self._after_step(ctrl)
        result = self._record()
        result.events.extend(self._evaluate_rules(self._rules))
        return result

    def _after_step(self, ctrl: Controls) -> None:
        pass

    def _zero_flows(self) -> dict[str, NDArray[np.float64]]:
        z = np.zeros((self.c, self.a))
        return {"new_e": z, "to_h": z, "to_d": z, "doses": z}

    # ------------------------------------------------------------------ metrics

    def check_invariants(self, tol: float = 1e-6) -> None:
        if (self.x < -tol).any():
            raise AssertionError("negative compartment")
        total = self.x.sum(axis=0)
        if not np.allclose(total, self.total0, rtol=0, atol=tol * max(1.0, self.total0.max())):
            raise AssertionError("population not conserved")

    def _active_threshold(self) -> float:
        return 1.0 if self.deterministic else 0.5

    def r_eff(self, ctrl: Controls) -> float:
        p = self.params
        s_nat = self.x[S_].sum(axis=0)
        x = self.x
        n_nat = (x[S_] + x[E_] + x[IA_] + x[IS_] + x[R_] + x[V_]).sum(axis=0)
        wpop = self.county_pop0 / self.county_pop0.sum()
        dur = infectious_duration(
            eps_e=p.eps_e,
            rho_a=p.rho_a,
            eps_h=p.eps_h,
            pa=p.pa,
            h=p.h,
            incubation_days=p.incubation_days,
            infectious_days=p.infectious_days,
            hospital_days=p.hospital_days,
            theta_s=float(ctrl.theta_s @ wpop),
            theta_a=float(ctrl.theta_a @ wpop),
            theta_e=float(ctrl.theta_e @ wpop),
        )
        m_bar = float(ctrl.m_c @ wpop)
        return p.beta * m_bar * spectral_radius(ngm(self.contact, s_nat, n_nat, dur))

    def _record(self) -> StepResult:
        x = self.x
        ctrl = self._last_controls
        flows = self._last_flows
        per_county = x.sum(axis=2)  # (8, C)
        new_inf_c = flows["new_e"].sum(axis=1)
        new_hosp_c = flows["to_h"].sum(axis=1)
        new_death_c = flows["to_d"].sum(axis=1)
        active_c = per_county[E_] + per_county[IA_] + per_county[IS_] + per_county[H_]
        doses_c = self.cum_doses.sum(axis=1)
        wpop = self.county_pop0

        # Per-county quantities stacked for national/state aggregation.
        risk_w = ctrl.perceived_risk * wpop
        mult_w = ctrl.m_c * wpop
        agg_rows = np.vstack(
            [per_county, new_inf_c, new_hosp_c, new_death_c, active_c, doses_c, risk_w, mult_w]
        )  # (15, C)
        state_agg = (self.state_m @ agg_rows.T).T  # (15, S)
        nat_agg = agg_rows.sum(axis=1)

        nat_capacity = float(ctrl.hospital_capacity_state.sum())
        r_eff = self.r_eff(ctrl)
        national = {
            "day": self._tick,
            "date": (self.start_date + dt.timedelta(days=self._tick)).isoformat(),
        }
        nat_vals = [
            *nat_agg[:8],
            nat_agg[8],
            nat_agg[9],
            nat_agg[10],
            nat_agg[11],
            nat_agg[4],
            nat_capacity,
            r_eff,
            nat_agg[12],
            nat_agg[13] / wpop.sum(),
            nat_agg[14] / wpop.sum(),
        ]
        for f, val in zip(POINT_FIELDS, nat_vals, strict=True):
            national[f] = float(val)
        self.national_hist.append(np.array(nat_vals, dtype=np.float64))

        # Per-age values (AGE_FIELDS order) for the national and state scopes.
        age_rows = np.stack(
            [
                x[E_] + x[IA_] + x[IS_] + x[H_],
                x[H_],
                flows["new_e"],
                flows["to_h"],
                flows["to_d"],
                x[D_],
                x[R_] + x[V_],
                self.cum_infections,
                self.cum_hospitalizations,
            ]
        )  # (K, C, A)
        nat_age = age_rows.sum(axis=1)  # (K, A)
        k = len(AGE_FIELDS)
        by_county = age_rows.transpose(1, 0, 2).reshape(self.c, k * self.a)
        state_age = np.asarray(self.state_m @ by_county).reshape(self.n_states, k, self.a)
        national.update(age_point(nat_age))
        self.national_age_hist.append(nat_age)
        self.state_age_hist.append(state_age)

        spop = self.state_pop0
        state_rows = np.column_stack(
            [
                *state_agg[:8],
                state_agg[8],
                state_agg[9],
                state_agg[10],
                state_agg[11],
                state_agg[4],
                ctrl.hospital_capacity_state,
                state_agg[12],
                state_agg[13] / spop,
                state_agg[14] / spop,
            ]
        )  # (S, fields)
        self.state_hist.append(state_rows)
        states = {}
        for i, st in enumerate(self.bundle.states):
            pt = {"day": self._tick, "date": national["date"]}
            pt.update({f: float(v) for f, v in zip(STATE_POINT_FIELDS, state_rows[i], strict=True)})
            states[st.fips] = pt

        self.county_hist.append(
            np.vstack(
                [
                    active_c,
                    new_inf_c,
                    new_hosp_c,
                    new_death_c,
                    per_county[H_],
                    per_county[D_],
                    per_county[R_],
                    per_county[V_],
                ]
            ).astype(np.float32)
        )

        events: list[dict[str, Any]] = []
        over = nat_agg[11] < self._active_threshold()
        self.outbreak_over = bool(over)
        if over and not self._outbreak_event_sent and self._tick > 0:
            self._outbreak_event_sent = True
            events.append({"type": "outbreak_ended", "day": self._tick})

        county_metrics = self.county_metrics()
        self.map_peaks = np.maximum(self.map_peaks, map_range_stat(county_metrics))
        return StepResult(
            day=self._tick,
            national=national,
            states=states,
            county_metrics=county_metrics,
            events=events,
            outbreak_over=self.outbreak_over,
            states_by_age=state_age,
        )

    def county_metrics(self) -> NDArray[np.float32]:
        per_county = self.x.sum(axis=2)
        pop = self.county_pop0
        scale = 1e5 / pop
        active = per_county[E_] + per_county[IA_] + per_county[IS_] + per_county[H_]
        out = np.empty((len(MAP_METRICS), self.c), dtype=np.float32)
        out[0] = active * scale
        out[1] = self.new_inf_ring.sum(axis=0) * scale
        out[2] = per_county[D_] * scale
        out[3] = per_county[H_] * scale
        out[4] = (per_county[R_] + per_county[V_]) / pop
        return out

    def county_metrics_at(self, day: int) -> NDArray[np.float32]:
        """The map metrics for a recorded day (0..tick), rebuilt from the county history.

        Same layout as county_metrics(), which they match for the current day up to float32
        rounding: the 7-day new-infection sum is taken over the stored daily values.
        """
        hist = self.county_hist.data
        if not 0 <= day < len(hist):
            raise IndexError(f"day {day} is not recorded (0..{len(hist) - 1})")
        col = {f: i for i, f in enumerate(COUNTY_HISTORY_FIELDS)}
        row = hist[day].astype(np.float64)
        week = hist[max(0, day - 6) : day + 1, col["new_infections"]].astype(np.float64)
        pop = self.county_pop0
        scale = 1e5 / pop
        out = np.empty((len(MAP_METRICS), self.c), dtype=np.float32)
        out[0] = row[col["active_infections"]] * scale
        out[1] = week.sum(axis=0) * scale
        out[2] = row[col["cumulative_deaths"]] * scale
        out[3] = row[col["hospitalized"]] * scale
        out[4] = (row[col["recovered"]] + row[col["vaccinated"]]) / pop
        return out

    def clone(self) -> SeirMetaEngine:
        """An independent copy at the current tick: state, history, interventions and RNG state.

        Stepping the copy with the same interventions reproduces the original exactly. The
        bundle (and arrays taken straight from it) are read-only and shared, not copied.
        """
        b = self.bundle
        memo = {id(x): x for x in (b, b.contact, b.state_membership, b.county_state_index)}
        return copy.deepcopy(self, memo)

    def current_result(self) -> StepResult:
        """Latest point without advancing (for reconnects); does not append history."""
        nat = self.national_hist.data[-1]
        date = (self.start_date + dt.timedelta(days=self._tick)).isoformat()
        national = {"day": self._tick, "date": date}
        national.update({f: float(v) for f, v in zip(POINT_FIELDS, nat, strict=True)})
        national.update(age_point(self.national_age_hist.data[-1]))
        srows = self.state_hist.data[-1]
        states = {}
        for i, st in enumerate(self.bundle.states):
            pt = {"day": self._tick, "date": date}
            pt.update({f: float(v) for f, v in zip(STATE_POINT_FIELDS, srows[i], strict=True)})
            states[st.fips] = pt
        return StepResult(
            day=self._tick,
            national=national,
            states=states,
            county_metrics=self.county_metrics(),
            outbreak_over=self.outbreak_over,
            states_by_age=self.state_age_hist.data[-1],
        )

    # ------------------------------------------------------------------ series

    def _dates(self, start: int, stop: int) -> list[str]:
        return [(self.start_date + dt.timedelta(days=d)).isoformat() for d in range(start, stop)]

    def national_series(self, start: int = 0) -> Series:
        data = self.national_hist.data[start:]
        out: Series = {
            "day": np.arange(start, start + len(data)),
            "date": self._dates(start, start + len(data)),
        }
        for i, f in enumerate(POINT_FIELDS):
            out[f] = data[:, i]
        self._add_age_columns(out, self.national_age_hist.data[start:], self.pop0.sum(axis=0))
        return out

    def state_series(self, state_fips: str, start: int = 0) -> Series:
        idx = self.bundle.state_fips_list.index(state_fips)
        data = self.state_hist.data[start:, idx, :]
        out: Series = {
            "day": np.arange(start, start + len(data)),
            "date": self._dates(start, start + len(data)),
        }
        for i, f in enumerate(STATE_POINT_FIELDS):
            out[f] = data[:, i]
        out["population"] = np.full(len(data), self.state_pop0[idx])
        age = self.state_age_hist.data[start:, idx].astype(np.float64)
        self._add_age_columns(out, age, self.state_pop_age0[idx])
        return out

    def _add_age_columns(
        self, out: Series, data: NDArray[np.float64], pop_by_age: NDArray[np.float64]
    ) -> None:
        """Per-age columns from ``data`` (days, K, A), plus constant ``population_age<a>``."""
        for k, f in enumerate(AGE_FIELDS):
            for a in range(self.a):
                out[age_key(f, a)] = data[:, k, a]
        for a in range(self.a):
            out[age_key("population", a)] = np.full(len(data), float(pop_by_age[a]))

    def county_series(self, county_index: int, start: int = 0) -> CountySeries:
        data = self.county_hist.data[start:, :, county_index].astype(np.float64)
        out: CountySeries = {
            "day": np.arange(start, start + len(data)),
            "date": self._dates(start, start + len(data)),
        }
        for i, f in enumerate(COUNTY_HISTORY_FIELDS):
            out[f] = data[:, i]
        out["population"] = np.full(len(data), self.county_pop0[county_index])
        return out

    # ------------------------------------------------------------------ interventions

    def apply_intervention(self, event: InterventionRecord) -> None:
        """Validate and record an intervention; it acts from the next step()."""
        if any(r.id == event.id for r in self._interventions):
            raise InterventionError("validation", f"duplicate intervention id {event.id}")
        params, ramp = validate(
            event.type,
            event.scope,
            event.params,
            event.ramp_days,
            set(self.bundle.state_fips_list),
        )
        self.check_available(event.type)
        event.params = params
        event.ramp_days = ramp
        event.started_tick = self._tick
        self._interventions.append(event)

    def check_available(self, type_: str) -> None:
        cm = self.scenario.countermeasures
        gated = {
            "vaccination": ("Vaccination", cm.vaccine_available_day),
            "treatment": ("Treatment", cm.treatment_available_day),
        }
        if type_ not in gated:
            return
        label, day = gated[type_]
        if day is None:
            raise InterventionError("not_available", f"{label} is not available in this scenario")
        if self._tick < day:
            raise InterventionError("not_available", f"{label} is available on day {day}")

    def end_intervention(self, intervention_id: str) -> None:
        """End an intervention (the user's action). If a rule started it, that rule stops acting
        in that area: the user's decision overrides the rule there."""
        rec = self._end_record(intervention_id)
        if rec.rule_id is not None:
            for rule in self._rules:
                for unit in rule.units.values():
                    if unit.intervention_id == rec.id:
                        unit.status, unit.intervention_id, unit.since = DONE, None, None
                        self.rules_version += 1

    def _end_record(self, intervention_id: str) -> InterventionRecord:
        for rec in self._interventions:
            if rec.id == intervention_id:
                if rec.ended_tick is not None:
                    raise InterventionError("validation", "intervention already ended")
                rec.ended_tick = self._tick
                return rec
        raise InterventionError("not_found", f"no intervention {intervention_id}")

    # ------------------------------------------------------------------ rules

    @property
    def rules(self) -> list[Rule]:
        return list(self._rules)

    def add_rule(self, rule_id: str, spec: dict[str, Any]) -> tuple[Rule, list[dict[str, Any]]]:
        """Validate and add a rule, then evaluate it on today's values (so a rule whose condition
        already holds acts now). Returns the rule and the events it caused."""
        if len(self._rules) >= MAX_RULES:
            raise InterventionError("validation", f"at most {MAX_RULES} rules per run")
        rule = build_rule(rule_id, spec, self._tick, self.bundle.state_fips_list)
        self._rules.append(rule)
        self.rules_version += 1
        return rule, self._evaluate_rules([rule])

    def remove_rule(
        self, rule_id: str, end_interventions: bool = False
    ) -> tuple[Rule, list[InterventionRecord]]:
        """Stop a rule. Interventions it is running keep going unless ``end_interventions``;
        returns the rule and the records ended."""
        for i, rule in enumerate(self._rules):
            if rule.id == rule_id:
                del self._rules[i]
                self.rules_version += 1
                ended = []
                if end_interventions:
                    for unit in rule.units.values():
                        if unit.status == ACTIVE and unit.intervention_id:
                            ended.append(self._end_record(unit.intervention_id))
                return rule, ended
        raise InterventionError("not_found", f"no rule {rule_id}")

    def _rule_metric(self, metric: str) -> NDArray[np.float64]:
        """A rule metric for every state (in bundle order) and, last, the nation."""
        nat = self.national_hist.data[-7:]
        st = self.state_hist.data[-7:]

        def latest(name: str) -> NDArray[np.float64]:
            return np.append(
                st[-1, :, STATE_POINT_FIELDS.index(name)], nat[-1, POINT_FIELDS.index(name)]
            )

        def week_mean(name: str) -> NDArray[np.float64]:
            s = st[:, :, STATE_POINT_FIELDS.index(name)].mean(axis=0)
            return np.append(s, nat[:, POINT_FIELDS.index(name)].mean())

        per_100k = 1e5 / np.append(self.state_pop0, self.county_pop0.sum())
        if metric == "hospitalized_per_100k":
            return latest("H") * per_100k
        if metric == "active_per_100k":
            return latest("active_infections") * per_100k
        if metric == "hospital_occupancy":
            h, cap = latest("H"), latest("hospital_capacity")
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.where(cap > 0, h / cap, np.where(h > 0, np.inf, 0.0))
        flows = {
            "new_infections_per_100k": "new_infections",
            "new_hospitalizations_per_100k": "new_hospitalizations",
            "new_deaths_per_100k": "new_deaths",
        }
        return week_mean(flows[metric]) * per_100k

    def _evaluate_rules(self, rules: list[Rule]) -> list[dict[str, Any]]:
        """Start and end rule interventions on today's values. Returns events: one
        intervention_started/ended per record and one rule_fired summary per rule that acted."""
        if not rules:
            return []
        cache: dict[str, NDArray[np.float64]] = {}

        def value(metric: str, unit: str) -> float:
            if metric not in cache:
                cache[metric] = self._rule_metric(metric)
            arr = cache[metric]
            return float(arr[-1] if unit == "national" else arr[self._state_idx[unit]])

        records = {r.id: r for r in self._interventions}
        events: list[dict[str, Any]] = []
        for rule in rules:
            started: list[str] = []
            ended: list[str] = []
            for unit, st in rule.units.items():
                if st.status == ACTIVE:
                    rec = records.get(st.intervention_id or "")
                    if rec is None or rec.ended_tick is not None:
                        st.status, st.intervention_id, st.since = DONE, None, None
                        self.rules_version += 1
                        continue
                    due = (
                        rule.end_after_days is not None
                        and self._tick - (st.since or 0) >= rule.end_after_days
                    ) or (
                        rule.end_metric is not None
                        and value(rule.end_metric, unit) < (rule.end_below or 0.0)
                    )
                    if due:
                        self._end_record(rec.id)
                        st.status = ARMED if rule.repeat else DONE
                        st.intervention_id, st.since = None, None
                        ended.append(unit)
                        events.append({"type": "intervention_ended", "intervention": rec.to_dict()})
                    continue
                if st.status != ARMED:
                    continue
                due = (rule.start_day is not None and self._tick >= rule.start_day) or (
                    rule.start_metric is not None
                    and value(rule.start_metric, unit) > (rule.start_above or 0.0)
                )
                if not due:
                    continue
                rec = InterventionRecord(
                    id=f"rule-{rule.id}-{unit}-{st.fired + 1}",
                    type=rule.type,
                    scope=unit_scope(unit),
                    params=dict(rule.params),
                    ramp_days=rule.ramp_days,
                    started_tick=self._tick,
                    rule_id=rule.id,
                )
                try:
                    self.apply_intervention(rec)
                except InterventionError as e:
                    # e.g. a vaccine not yet available: stay armed and try again tomorrow.
                    if st.waiting != e.message:
                        st.waiting = e.message
                        self.rules_version += 1
                    continue
                records[rec.id] = rec
                st.status, st.intervention_id, st.since, st.waiting = (
                    ACTIVE,
                    rec.id,
                    self._tick,
                    None,
                )
                st.fired += 1
                started.append(unit)
                events.append({"type": "intervention_started", "intervention": rec.to_dict()})
            if started or ended:
                self.rules_version += 1
                events.append(
                    {
                        "type": "rule_fired",
                        "rule_id": rule.id,
                        "day": self._tick,
                        "started": started,
                        "ended": ended,
                    }
                )
        return events

    def compartment_totals(self) -> dict[str, NDArray[np.float64]]:
        return {name: self.x[i].copy() for i, name in enumerate(COMPARTMENTS)}
