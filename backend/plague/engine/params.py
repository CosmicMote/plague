"""Derived parameters, beta calibration and next-generation matrices (spec 7.4).

Daily transition probabilities are ``p = 1/duration`` (docs/decisions.md #1), so the mean number
of days spent in a compartment equals the configured duration and the infectiousness-weighted
duration below is exact for the daily-step model.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from plague.scenario import Scenario

FloatArray = NDArray[np.float64]


def daily_prob(duration_days: float | None) -> float:
    """Daily exit probability for a compartment with the given mean residence (None = never)."""
    if duration_days is None:
        return 0.0
    return min(1.0, 1.0 / float(duration_days))


@dataclass(frozen=True)
class DerivedParams:
    p_sigma: float  # E exit
    p_gamma: float  # Ia/Is exit
    p_eta: float  # H exit
    p_wane: float  # R -> S
    p_wane_vaccine: float  # V -> S
    incubation_days: float
    infectious_days: float
    hospital_days: float
    eps_e: float
    rho_a: float
    eps_h: float
    pa: FloatArray  # (A,) asymptomatic fraction
    h: FloatArray  # (A,) P(hospitalized | symptomatic)
    d: FloatArray  # (A,) P(death | hospitalized)
    duration_weight: FloatArray  # (A,) D_b
    beta: float


def infectious_duration(
    *,
    eps_e: float,
    rho_a: float,
    eps_h: float,
    pa: FloatArray,
    h: FloatArray,
    incubation_days: float,
    infectious_days: float,
    hospital_days: float,
    theta_s: float = 0.0,
    theta_a: float = 0.0,
    theta_e: float = 0.0,
) -> FloatArray:
    """Infectiousness-weighted duration per infection by age, ``D_b`` (optionally with isolation
    and tracing reductions applied, for R_eff)."""
    return (
        eps_e * (1 - theta_e) * incubation_days
        + ((1 - pa) * (1 - theta_s) + pa * rho_a * (1 - theta_a)) * infectious_days
        + eps_h * (1 - pa) * h * hospital_days
    )


def ngm(contact: FloatArray, n_target: FloatArray, n_source: FloatArray, dur: FloatArray):
    """Next-generation matrix with beta = 1: ``K_ab = C_ab * (n_target_a / n_source_b) * D_b``."""
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(n_source[None, :] > 0, n_target[:, None] / n_source[None, :], 0.0)
    return contact * ratio * dur[None, :]


def spectral_radius(m: FloatArray) -> float:
    return float(np.max(np.abs(np.linalg.eigvals(m))))


def calibrate_beta(r0: float, contact: FloatArray, pop: FloatArray, dur: FloatArray) -> float:
    rho = spectral_radius(ngm(contact, pop, pop, dur))
    if rho <= 0:
        raise ValueError("next-generation matrix has zero spectral radius")
    return r0 / rho


def derive(scenario: Scenario, contact: FloatArray, national_pop: FloatArray) -> DerivedParams:
    p = scenario.pathogen
    pa = np.asarray(p.asymptomatic_fraction, dtype=np.float64)
    h = np.asarray(p.hospitalization_rate, dtype=np.float64)
    d = np.asarray(p.hospital_fatality, dtype=np.float64)
    dur = infectious_duration(
        eps_e=p.exposed_relative_infectiousness,
        rho_a=p.asymptomatic_relative_infectiousness,
        eps_h=p.hospital_relative_infectiousness,
        pa=pa,
        h=h,
        incubation_days=p.incubation_days,
        infectious_days=p.infectious_days,
        hospital_days=p.hospital_days,
    )
    beta = calibrate_beta(p.r0, contact, national_pop, dur)
    return DerivedParams(
        p_sigma=daily_prob(p.incubation_days),
        p_gamma=daily_prob(p.infectious_days),
        p_eta=daily_prob(p.hospital_days),
        p_wane=daily_prob(p.immunity_duration_days),
        p_wane_vaccine=daily_prob(p.vaccine_immunity_days),
        incubation_days=p.incubation_days,
        infectious_days=p.infectious_days,
        hospital_days=p.hospital_days,
        eps_e=p.exposed_relative_infectiousness,
        rho_a=p.asymptomatic_relative_infectiousness,
        eps_h=p.hospital_relative_infectiousness,
        pa=pa,
        h=h,
        d=d,
        duration_weight=dur,
        beta=beta,
    )


def derived_stats(scenario: Scenario, national_pop: FloatArray) -> dict:
    """Display stats for the scenario form (spec 7.4): IFR by age and overall, IHR, generation
    time. ``national_pop`` is the (A,) national population used as weights."""
    p = scenario.pathogen
    pa = np.asarray(p.asymptomatic_fraction)
    h = np.asarray(p.hospitalization_rate)
    d = np.asarray(p.hospital_fatality)
    ihr = (1 - pa) * h
    ifr = ihr * d
    w = national_pop / national_pop.sum()
    return {
        "ifr_by_age": ifr.tolist(),
        "ifr_overall": float((ifr * w).sum()),
        "ihr_by_age": ihr.tolist(),
        "ihr_overall": float((ihr * w).sum()),
        "generation_time_days": p.incubation_days + p.infectious_days,
        "r0": p.r0,
    }
