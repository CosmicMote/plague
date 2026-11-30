"""Interventions (spec 7.9): catalog, validation, ramps and combination into per-county effects.

Combination rule: overlapping interventions of a type act as independent effects,
``1 − Π(1 − r_k)``. Exceptions (docs/decisions.md): vaccination dose rates add up, and hospital
surge capacity increases add up (they are amounts, not fractions).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from plague.engine.base import InterventionRecord

FloatArray = NDArray[np.float64]


def _num(default, lo, hi, unit="", label="", step=0.01):
    return {
        "kind": "number",
        "default": default,
        "min": lo,
        "max": hi,
        "unit": unit,
        "label": label,
        "step": step,
    }


CATALOG: dict[str, dict[str, Any]] = {
    "distancing": {
        "label": "Social distancing / lockdown",
        "description": (
            "Mandated contact reduction, realized through compliance (public trust, mandate "
            "fatigue). Mobility reduction scales commuting out of the affected counties."
        ),
        "ramp_days": 3,
        "params": {
            "contact_reduction": _num(0.5, 0.0, 0.9, "fraction", "Contact reduction"),
            "mobility_reduction": _num(0.5, 0.0, 0.9, "fraction", "Commuting reduction"),
        },
    },
    "travel_restriction": {
        "label": "Air travel restriction",
        "description": (
            "Scales air travel from counties in scope; for a state scope also travel into it. "
            "Applies on top of voluntary travel reduction."
        ),
        "ramp_days": 2,
        "params": {"air_reduction": _num(0.9, 0.0, 1.0, "fraction", "Air travel reduction")},
    },
    "testing_isolation": {
        "label": "Testing and isolation",
        "description": (
            "Detected symptomatic (and optionally screened asymptomatic) cases isolate, reducing "
            "their infectiousness. Detection delay shortens the infectious time it removes."
        ),
        "ramp_days": 7,
        "params": {
            "symptomatic_detection": _num(0.6, 0.0, 1.0, "fraction", "Symptomatic detection"),
            "asymptomatic_screening": _num(0.0, 0.0, 1.0, "fraction", "Asymptomatic screening"),
            "detection_delay_days": _num(2.0, 0.0, 14.0, "days", "Detection delay", 0.5),
            "isolation_effectiveness": _num(0.7, 0.0, 1.0, "fraction", "Isolation effectiveness"),
        },
    },
    "contact_tracing": {
        "label": "Contact tracing",
        "description": (
            "Traces contacts of detected cases, further reducing asymptomatic (and presymptomatic) "
            "spread. Requires testing & isolation in an overlapping scope; limited by capacity."
        ),
        "ramp_days": 7,
        "params": {
            "tracing_efficiency": _num(0.5, 0.0, 1.0, "fraction", "Tracing efficiency"),
            "capacity_per_100k_per_day": _num(
                5.0, 0.0, 1000.0, "cases/100k/day", "Tracing capacity", 1.0
            ),
        },
    },
    "vaccination": {
        "label": "Vaccination campaign",
        "description": (
            "Doses per day allocated by priority, capped at vaccine_uptake_cap × public_trust of "
            "each group. Available from the scenario's vaccine_available_day."
        ),
        "ramp_days": 7,
        "params": {
            "doses_per_100k_per_day": _num(300.0, 0.0, 5000.0, "doses/100k/day", "Dose rate", 10),
            "priority": {
                "kind": "enum",
                "default": "oldest-first",
                "options": ["oldest-first", "youngest-first", "proportional"],
                "label": "Priority",
            },
        },
    },
    "treatment": {
        "label": "Treatment",
        "description": (
            "Effective treatment for hospitalized patients reduces hospital fatality by the "
            "scenario's treatment_efficacy. Available from treatment_available_day."
        ),
        "ramp_days": 14,
        "params": {"coverage": _num(0.8, 0.0, 1.0, "fraction", "Coverage")},
    },
    "hospital_surge": {
        "label": "Hospital surge capacity",
        "description": "Increases available beds in the states in scope.",
        "ramp_days": 14,
        "params": {
            "capacity_increase": _num(0.5, 0.0, 2.0, "fraction of baseline", "Capacity increase")
        },
    },
}

PRIORITY_ORDER = {
    "oldest-first": [4, 3, 2, 1, 0],
    "youngest-first": [0, 1, 2, 3, 4],
}


class InterventionError(Exception):
    """Validation or availability error; ``code`` maps to an HTTP status in the API."""

    def __init__(self, code: str, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.code = code  # "validation" | "not_available" | "not_found"
        self.message = message
        self.fields = fields or {}


def validate(
    type_: str,
    scope: str,
    params: dict[str, Any] | None,
    ramp_days: float | None,
    state_fips: set[str],
) -> tuple[dict[str, Any], float]:
    """Return (params with defaults filled, ramp_days). Raises InterventionError."""
    if type_ not in CATALOG:
        raise InterventionError(
            "validation", f"unknown intervention type {type_!r}", {"type": "unknown"}
        )
    if scope != "national":
        if not scope.startswith("state:") or scope[6:] not in state_fips:
            raise InterventionError(
                "validation",
                f"invalid scope {scope!r}; use 'national' or 'state:<2-digit FIPS>'",
                {"scope": "invalid scope"},
            )
    spec = CATALOG[type_]
    params = dict(params or {})
    unknown = set(params) - set(spec["params"])
    errors: dict[str, str] = {f"params.{k}": "unknown parameter" for k in unknown}
    out: dict[str, Any] = {}
    for name, ps in spec["params"].items():
        val = params.get(name, ps["default"])
        if ps["kind"] == "enum":
            if val not in ps["options"]:
                errors[f"params.{name}"] = f"must be one of {ps['options']}"
            out[name] = val
            continue
        try:
            val = float(val)
        except (TypeError, ValueError):
            errors[f"params.{name}"] = "must be a number"
            continue
        if not np.isfinite(val) or not ps["min"] <= val <= ps["max"]:
            errors[f"params.{name}"] = f"must be between {ps['min']} and {ps['max']}"
        out[name] = val
    ramp = spec["ramp_days"] if ramp_days is None else ramp_days
    try:
        ramp = float(ramp)
        if not 0 <= ramp <= 365:
            errors["ramp_days"] = "must be between 0 and 365"
    except (TypeError, ValueError):
        errors["ramp_days"] = "must be a number"
    if errors:
        raise InterventionError("validation", "invalid intervention parameters", errors)
    return out, ramp


def strength(rec: InterventionRecord, t: int) -> float:
    """Effect strength during the step from day t to t+1 (spec 7.9 ramps).

    Rises linearly over ``ramp_days`` from the start (the first step after starting already gets
    ``1/ramp_days``) and decays linearly over ``ramp_days`` after the end.
    """
    if t < rec.started_tick:
        return 0.0
    ramp = rec.ramp_days
    up = 1.0 if ramp <= 0 else min(1.0, (t - rec.started_tick + 1) / ramp)
    if rec.ended_tick is None or t < rec.ended_tick:
        return up
    down = 0.0 if ramp <= 0 else max(0.0, 1.0 - (t - rec.ended_tick + 1) / ramp)
    return min(up, down)


@dataclass
class Effects:
    contact_nominal: FloatArray  # (C,) mandated contact reduction
    mobility_nominal: FloatArray  # (C,) mandated commuting reduction
    air_origin: FloatArray  # (C,)
    air_dest: FloatArray  # (C,)
    theta_s: FloatArray  # (C,) symptomatic isolation
    screening: FloatArray  # (C,) asymptomatic isolation via screening
    detected_s: FloatArray  # (C,) symptomatic detection fraction
    tracing: list[tuple[NDArray[np.bool_], float, float]]  # (mask, efficiency*f, capacity)
    vaccination: list[tuple[str, NDArray[np.bool_], float, str]]  # (id, mask, rate*f, priority)
    treatment: FloatArray  # (C,)
    surge_state: FloatArray  # (S,)


class Combiner:
    """Turns the intervention log into per-county effects at a tick."""

    def __init__(self, county_state: NDArray, state_fips: list[str], public_trust: float):
        self.county_state = county_state
        self.state_fips = state_fips
        self.state_pos = {f: i for i, f in enumerate(state_fips)}
        self.trust = public_trust
        self.c = len(county_state)
        self._mask_cache: dict[str, NDArray[np.bool_]] = {}

    def mask(self, scope: str) -> NDArray[np.bool_]:
        if scope not in self._mask_cache:
            if scope == "national":
                m = np.ones(self.c, dtype=bool)
            else:
                m = self.county_state == self.state_pos[scope[6:]]
            self._mask_cache[scope] = m
        return self._mask_cache[scope]

    def state_mask(self, scope: str) -> NDArray[np.bool_]:
        s = np.zeros(len(self.state_fips), dtype=bool)
        if scope == "national":
            s[:] = True
        else:
            s[self.state_pos[scope[6:]]] = True
        return s

    def resolve(self, records: list[InterventionRecord], t: int, p_gamma: float) -> Effects:
        c = self.c
        keep = {
            k: np.ones(c)
            for k in ("contact", "mobility", "air_o", "air_d", "theta_s", "screen", "det", "treat")
        }
        surge = np.zeros(len(self.state_fips))
        tracing, vaccination = [], []
        for rec in records:
            f = strength(rec, t)
            if f <= 0:
                continue
            m = self.mask(rec.scope)
            p = rec.params
            if rec.type == "distancing":
                keep["contact"][m] *= 1 - p["contact_reduction"] * f
                keep["mobility"][m] *= 1 - p["mobility_reduction"] * f
            elif rec.type == "travel_restriction":
                keep["air_o"][m] *= 1 - p["air_reduction"] * f
                if rec.scope != "national":
                    keep["air_d"][m] *= 1 - p["air_reduction"] * f
            elif rec.type == "testing_isolation":
                # Fraction of a detected case's infectious time remaining after the delay.
                still = (1 - p_gamma) ** p["detection_delay_days"]
                iso = p["isolation_effectiveness"] * self.trust * still
                keep["theta_s"][m] *= 1 - p["symptomatic_detection"] * f * iso
                keep["screen"][m] *= 1 - p["asymptomatic_screening"] * f * iso
                keep["det"][m] *= 1 - p["symptomatic_detection"] * f
            elif rec.type == "contact_tracing":
                tracing.append((m, p["tracing_efficiency"] * f, p["capacity_per_100k_per_day"]))
            elif rec.type == "vaccination":
                vaccination.append((rec.id, m, p["doses_per_100k_per_day"] * f, p["priority"]))
            elif rec.type == "treatment":
                keep["treat"][m] *= 1 - p["coverage"] * f
            elif rec.type == "hospital_surge":
                surge[self.state_mask(rec.scope)] += p["capacity_increase"] * f
        return Effects(
            contact_nominal=1 - keep["contact"],
            mobility_nominal=1 - keep["mobility"],
            air_origin=1 - keep["air_o"],
            air_dest=1 - keep["air_d"],
            theta_s=1 - keep["theta_s"],
            screening=1 - keep["screen"],
            detected_s=1 - keep["det"],
            tracing=tracing,
            vaccination=vaccination,
            treatment=1 - keep["treat"],
            surge_state=surge,
        )


def tracing_reduction(
    effects: Effects, new_symptomatic: FloatArray, population: FloatArray
) -> FloatArray:
    """Per-county tracing reduction θ_trace (spec 7.9 contact_tracing).

    ``θ = efficiency · min(1, capacity / detected_rate) · θ_s`` where ``θ_s`` (detection ×
    isolation × trust × delay factor) is the county's combined testing effect, so tracing has no
    effect without testing. The detected-case rate is pooled over each intervention's scope.
    """
    keep = np.ones_like(population)
    for mask, eff, capacity in effects.tracing:
        detected = float((new_symptomatic[mask] * effects.detected_s[mask]).sum())
        rate = detected / max(float(population[mask].sum()), 1.0) * 1e5
        ratio = 1.0 if rate <= capacity else capacity / rate
        keep[mask] *= 1 - eff * ratio * effects.theta_s[mask]
    return 1 - keep


def allocate_doses(
    budget: FloatArray, available: FloatArray, priority: str, integer: bool
) -> FloatArray:
    """Allocate a per-county dose budget (C,) over age groups given availability (C, A)."""
    out = np.zeros_like(available)
    if priority == "proportional":
        total = available.sum(axis=1)
        frac = np.where(total > 0, np.minimum(1.0, budget / np.maximum(total, 1e-300)), 0.0)
        out = available * frac[:, None]
        return np.floor(out) if integer else out
    remaining = budget.copy()
    for a in PRIORITY_ORDER[priority]:
        give = np.minimum(remaining, available[:, a])
        out[:, a] = give
        remaining -= give
    return out


def has_overlapping_testing(records: list[InterventionRecord], scope: str) -> bool:
    """True if an active testing_isolation overlaps ``scope`` (for the UI warning)."""
    for r in records:
        if r.type != "testing_isolation" or r.ended_tick is not None:
            continue
        if r.scope == "national" or scope == "national" or r.scope == scope:
            return True
    return False
