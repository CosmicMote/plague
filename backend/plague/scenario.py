"""Scenario model (spec 7.3). Pure Pydantic; shared by the engine and the API.

All numeric defaults are illustrative assumptions for a toy model, not calibrated estimates.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

N_AGES = 5
AGE_LABELS = ["0-17", "18-39", "40-64", "65-79", "80+"]
SCHEMA_VERSION = 1

Fraction = Annotated[float, Field(ge=0.0, le=1.0)]
AgeFractions = Annotated[list[Fraction], Field(min_length=N_AGES, max_length=N_AGES)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# COVID-like illustrative values (Appendix B) used for per-age defaults.
_DEFAULT_ASYMPTOMATIC = [0.5, 0.4, 0.3, 0.25, 0.2]
_DEFAULT_HOSPITALIZATION = [0.005, 0.03, 0.08, 0.20, 0.35]
_DEFAULT_HOSPITAL_FATALITY = [0.01, 0.03, 0.10, 0.20, 0.35]


class Pathogen(_Model):
    r0: float = Field(2.5, ge=0.5, le=20)
    incubation_days: float = Field(4.0, ge=1, le=21)
    exposed_relative_infectiousness: Fraction = 0.0
    infectious_days: float = Field(5.0, ge=1, le=30)
    asymptomatic_fraction: AgeFractions = Field(default_factory=lambda: list(_DEFAULT_ASYMPTOMATIC))
    asymptomatic_relative_infectiousness: Fraction = 0.5
    hospitalization_rate: AgeFractions = Field(
        default_factory=lambda: list(_DEFAULT_HOSPITALIZATION)
    )
    hospital_days: float = Field(8.0, ge=1, le=60)
    hospital_fatality: AgeFractions = Field(
        default_factory=lambda: list(_DEFAULT_HOSPITAL_FATALITY)
    )
    hospital_relative_infectiousness: Fraction = 0.0
    immunity_duration_days: float | None = Field(None, ge=1, le=36500)
    vaccine_immunity_days: float | None = Field(None, ge=1, le=36500)


class SeedCountyMode(StrEnum):
    random_population_weighted = "random_population_weighted"
    random_uniform = "random_uniform"
    fips = "fips"


class Population(_Model):
    initial_immune_fraction: float = Field(0.0, ge=0.0, le=0.95)
    initial_infected: int = Field(10, ge=1, le=10000)
    seed_county_mode: SeedCountyMode = SeedCountyMode.random_population_weighted
    seed_county_fips: str | None = Field(None, pattern=r"^\d{5}$")

    @model_validator(mode="after")
    def _fips_required(self) -> Self:
        if self.seed_county_mode == SeedCountyMode.fips and not self.seed_county_fips:
            raise ValueError("seed_county_fips is required when seed_county_mode is 'fips'")
        return self


class RiskWeights(_Model):
    local: Fraction = 0.4
    state: Fraction = 0.4
    national: Fraction = 0.2

    @model_validator(mode="after")
    def _sum_to_one(self) -> Self:
        if abs(self.local + self.state + self.national - 1.0) > 1e-6:
            raise ValueError("risk_weights must sum to 1")
        return self


class Response(_Model):
    public_trust: Fraction = 0.7
    voluntary_max_reduction: float = Field(0.45, ge=0.0, le=0.95)
    risk_half_saturation: float = Field(25.0, gt=0.0, le=10000)
    risk_ema_halflife_days: float = Field(5.0, ge=0.5, le=120)
    risk_weights: RiskWeights = Field(default_factory=RiskWeights)
    deaths_signal_weight: float = Field(10.0, ge=0.0, le=1000)
    voluntary_mobility_factor: Fraction = 0.5
    fatigue_days: float = Field(60.0, ge=1, le=3650)
    fatigue_strength: Fraction = 0.5
    mandate_fatigue_days: float = Field(45.0, ge=1, le=3650)
    mandate_fatigue_strength: Fraction = 0.5


class Mobility(_Model):
    commute_time_fraction: float = Field(0.30, ge=0.0, le=0.5)
    air_trip_duration_days: float = Field(4.0, ge=0.5, le=30)
    air_travel_scale: float = Field(1.0, ge=0.0, le=10.0)


class HealthSystem(_Model):
    hospital_beds_available_per_1000: float = Field(1.0, ge=0.0, le=20)
    overflow_mortality_multiplier: float = Field(2.0, ge=1.0, le=10)


class Countermeasures(_Model):
    vaccine_available_day: int | None = Field(None, ge=0, le=36500)
    vaccine_efficacy: Fraction = 0.9
    vaccine_uptake_cap: Fraction = 0.95
    treatment_available_day: int | None = Field(None, ge=0, le=36500)
    treatment_efficacy: Fraction = 0.5


def _today_utc() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


class RunSettings(_Model):
    seed: int | None = Field(None, ge=0, lt=2**63)
    start_date: dt.date = Field(default_factory=_today_utc)
    max_days: int = Field(1825, ge=1, le=3650)
    deterministic: bool = False


class Scenario(_Model):
    schema_version: int = SCHEMA_VERSION
    name: str = Field("Untitled scenario", max_length=200)
    notes: str = Field("", max_length=10000)
    pathogen: Pathogen = Field(default_factory=Pathogen)
    population: Population = Field(default_factory=Population)
    response: Response = Field(default_factory=Response)
    mobility: Mobility = Field(default_factory=Mobility)
    health_system: HealthSystem = Field(default_factory=HealthSystem)
    countermeasures: Countermeasures = Field(default_factory=Countermeasures)
    run: RunSettings = Field(default_factory=RunSettings)
    # Informational only (spec 10): the seed a previous run resolved to.
    resolved_seed: int | None = Field(None, ge=0, lt=2**63)

    @field_validator("schema_version")
    @classmethod
    def _schema(cls, v: int) -> int:
        if v != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {v}; expected {SCHEMA_VERSION}")
        return v
