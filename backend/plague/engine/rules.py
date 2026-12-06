"""Automatic intervention rules: start (and optionally end) an intervention when a condition holds.

A rule names an intervention (type, params, ramp) and where it applies: nationally, in one state,
or in each state separately. It starts the intervention on a given day or when a metric for that
area rises above a threshold, and ends it after a number of days or when a metric falls below a
threshold (or never). A repeating rule re-arms after ending, so it can start again.

Rules are evaluated at the end of each simulated day, on that day's values, and once when a rule
is added. An intervention a rule starts acts from the next step, exactly as if the user had
started it at that moment. Rules are part of the run state, so a branched run inherits them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from plague.engine.interventions import InterventionError, validate

# Metrics a rule can watch, per area (a state or the nation). "per 100k" rates use the area's
# population; daily flows are 7-day averages so a single noisy day does not flip a rule.
RULE_METRICS: dict[str, dict[str, str]] = {
    "hospitalized_per_100k": {"label": "Hospitalized", "unit": "per 100k"},
    "hospital_occupancy": {"label": "Hospital occupancy", "unit": "fraction of beds"},
    "new_hospitalizations_per_100k": {
        "label": "New hospitalizations (7-day avg)",
        "unit": "per 100k per day",
    },
    "new_infections_per_100k": {
        "label": "New infections (7-day avg)",
        "unit": "per 100k per day",
    },
    "new_deaths_per_100k": {"label": "New deaths (7-day avg)", "unit": "per 100k per day"},
    "active_per_100k": {"label": "Active infections", "unit": "per 100k"},
}

EACH_STATE = "each_state"
MAX_RULES = 50

ARMED, ACTIVE, DONE = "armed", "active", "done"


@dataclass
class UnitState:
    """A rule's state in one area ("national" or a state FIPS)."""

    status: str = ARMED
    intervention_id: str | None = None
    since: int | None = None  # tick the current intervention started
    fired: int = 0  # how many interventions this rule has started here
    waiting: str | None = None  # why a due start could not happen yet (e.g. not available)


@dataclass
class Rule:
    id: str
    type: str
    params: dict[str, Any]
    ramp_days: float
    scope: str  # "national" | "state:<fips>" | "each_state"
    start_day: int | None = None
    start_metric: str | None = None
    start_above: float | None = None
    end_after_days: int | None = None
    end_metric: str | None = None
    end_below: float | None = None
    repeat: bool = False
    label: str = ""
    created_tick: int = 0
    units: dict[str, UnitState] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["units"] = {k: asdict(u) for k, u in self.units.items()}
        return out


def build_rule(
    rule_id: str,
    spec: dict[str, Any],
    tick: int,
    state_fips: list[str],
) -> Rule:
    """Validate a rule request and return the Rule. Raises InterventionError("validation")."""
    errors: dict[str, str] = {}
    scope = spec.get("scope", "national")
    if scope == EACH_STATE:
        check_scope = f"state:{state_fips[0]}"
    else:
        check_scope = scope
    try:
        params, ramp = validate(
            spec.get("type", ""),
            check_scope,
            spec.get("params"),
            spec.get("ramp_days"),
            set(state_fips),
        )
    except InterventionError as e:
        raise InterventionError("validation", e.message, e.fields) from e

    start_day, start_metric = spec.get("start_day"), spec.get("start_metric")
    start_above = spec.get("start_above")
    if (start_day is None) == (start_metric is None):
        errors["start"] = "give either start_day or start_metric (with start_above)"
    if start_day is not None and start_day < tick:
        errors["start_day"] = f"must be today (day {tick}) or later"
    if start_metric is not None:
        if start_metric not in RULE_METRICS:
            errors["start_metric"] = f"must be one of {sorted(RULE_METRICS)}"
        if start_above is None or start_above < 0:
            errors["start_above"] = "a threshold of 0 or more is required"
    elif start_above is not None:
        errors["start_above"] = "only with start_metric"

    end_after, end_metric = spec.get("end_after_days"), spec.get("end_metric")
    end_below = spec.get("end_below")
    if end_after is not None and end_metric is not None:
        errors["end"] = "give at most one of end_after_days and end_metric"
    if end_after is not None and end_after < 1:
        errors["end_after_days"] = "must be at least 1"
    if end_metric is not None:
        if end_metric not in RULE_METRICS:
            errors["end_metric"] = f"must be one of {sorted(RULE_METRICS)}"
        if end_below is None or end_below < 0:
            errors["end_below"] = "a threshold of 0 or more is required"
        elif end_metric == start_metric and start_above is not None and end_below >= start_above:
            # Otherwise the rule would end the day after it starts and, repeating, flap daily.
            errors["end_below"] = "must be below the start threshold"
    elif end_below is not None:
        errors["end_below"] = "only with end_metric"

    repeat = bool(spec.get("repeat", False))
    if repeat and (start_metric is None or (end_after is None and end_metric is None)):
        errors["repeat"] = "a repeating rule needs a metric start and an end condition"
    if errors:
        raise InterventionError("validation", "invalid rule", errors)

    units = (
        state_fips if scope == EACH_STATE else ["national" if scope == "national" else scope[6:]]
    )
    return Rule(
        id=rule_id,
        type=spec["type"],
        params=params,
        ramp_days=ramp,
        scope=scope,
        start_day=start_day,
        start_metric=start_metric,
        start_above=start_above,
        end_after_days=end_after,
        end_metric=end_metric,
        end_below=end_below,
        repeat=repeat,
        label=str(spec.get("label") or "")[:120],
        created_tick=tick,
        units={u: UnitState() for u in units},
    )


def unit_scope(unit: str) -> str:
    """The intervention scope for a rule unit."""
    return "national" if unit == "national" else f"state:{unit}"
