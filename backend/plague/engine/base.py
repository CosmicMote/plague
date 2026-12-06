"""Engine protocol (spec 7.12) and the value types exchanged with the runner.

The runner and API depend only on this module. The engine knows ticks, never wall-clock time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from plague.data.bundle import Bundle
    from plague.scenario import Scenario

Series = dict[str, NDArray[Any] | list[Any]]  # columnar: field -> values by day
CountySeries = Series

# Fields of the national (and, minus r_eff, per-state) series points (spec 7.11).
POINT_FIELDS = [
    "S",
    "E",
    "Ia",
    "Is",
    "H",
    "R",
    "D",
    "V",
    "new_infections",
    "new_hospitalizations",
    "new_deaths",
    "active_infections",
    "hospital_occupancy",
    "hospital_capacity",
    "r_eff",
    "doses_given_cum",
    "perceived_risk_mean",
    "mean_contact_multiplier",
]
STATE_POINT_FIELDS = [f for f in POINT_FIELDS if f != "r_eff"]

# Per-age-group quantities kept for the national and state scopes (not counties). On the wire
# each is one flat field per age group, ``<field>_age<a>`` (see age_key). "immune" is R + V;
# the cumulative counts include the initial seed infections.
AGE_FIELDS = [
    "active_infections",
    "hospitalized",
    "new_infections",
    "new_hospitalizations",
    "new_deaths",
    "cumulative_deaths",
    "immune",
    "cumulative_infections",
    "cumulative_hospitalizations",
]


def age_key(field: str, age: int) -> str:
    return f"{field}_age{age}"


def age_point(rows: NDArray[np.floating]) -> dict[str, float]:
    """Flatten one scope's per-age values, shape ``(len(AGE_FIELDS), A)``, into point fields."""
    return {
        age_key(f, a): float(rows[k, a])
        for k, f in enumerate(AGE_FIELDS)
        for a in range(rows.shape[1])
    }


# Per-county map metrics sent in each frame (spec 7.11), metric-major layout [metric][county].
MAP_METRICS = [
    "active_per_100k",
    "new_infections_7d_per_100k",
    "cumulative_deaths_per_100k",
    "hospitalized_per_100k",
    "immune_fraction",
]

# Per-county stored history (docs/decisions.md #2): 8 float32 fields per county per day.
COUNTY_HISTORY_FIELDS = [
    "active_infections",
    "new_infections",
    "new_hospitalizations",
    "new_deaths",
    "hospitalized",
    "cumulative_deaths",
    "recovered",
    "vaccinated",
]

INTERVENTION_TYPES = [
    "distancing",
    "travel_restriction",
    "testing_isolation",
    "contact_tracing",
    "vaccination",
    "treatment",
    "hospital_surge",
]


@dataclass
class InterventionRecord:
    id: str
    type: str
    scope: str  # "national" | "state:<fips>"
    params: dict[str, Any]
    ramp_days: float
    started_tick: int
    ended_tick: int | None = None
    replaces: str | None = None
    rule_id: str | None = None  # the automatic rule that started it, if any

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "scope": self.scope,
            "params": dict(self.params),
            "ramp_days": self.ramp_days,
            "started_tick": self.started_tick,
            "ended_tick": self.ended_tick,
            "replaces": self.replaces,
            "rule_id": self.rule_id,
        }


# The record the runner hands to apply_intervention().
InterventionStart = InterventionRecord


@dataclass
class RunInfo:
    resolved_seed: int
    seed_county_index: int
    derived_stats: dict[str, Any]
    beta: float


@dataclass
class StepResult:
    day: int
    national: dict[str, Any]
    states: dict[str, dict[str, Any]]
    county_metrics: NDArray[np.float32]  # (len(MAP_METRICS), C), metric-major
    events: list[dict[str, Any]] = field(default_factory=list)
    outbreak_over: bool = False
    # (S, len(AGE_FIELDS), A) per-age values by state, in bundle state order. Kept out of
    # ``states`` so frames (which carry every state's latest point) stay small; the runner
    # merges one state's row into selection points when that state is selected.
    states_by_age: NDArray[np.floating] | None = None


class Engine(Protocol):
    def initialize(self, scenario: Scenario, bundle: Bundle) -> RunInfo: ...

    def step(self) -> StepResult: ...

    def apply_intervention(self, event: InterventionStart) -> None: ...

    def end_intervention(self, intervention_id: str) -> None: ...

    @property
    def tick(self) -> int: ...

    def county_series(self, county_index: int, start: int = 0) -> CountySeries: ...

    def state_series(self, state_fips: str, start: int = 0) -> Series: ...

    def national_series(self, start: int = 0) -> Series: ...

    def current_result(self) -> StepResult: ...

    # Automatic intervention rules (plague.engine.rules); ``rules_version`` changes whenever a
    # rule or its per-area state does, so the runner knows when to resend them.
    rules_version: int

    @property
    def rules(self) -> list[Any]: ...

    def add_rule(self, rule_id: str, spec: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]: ...

    def remove_rule(self, rule_id: str, end_interventions: bool = False) -> tuple[Any, list]: ...

    def clone(self) -> Engine: ...

    @property
    def interventions(self) -> list[InterventionRecord]: ...
