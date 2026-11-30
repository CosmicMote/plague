"""Pathogen presets (spec Appendix B). Illustrative only; not estimates of any real pathogen."""

from __future__ import annotations

from plague.scenario import Pathogen

_SHARED = {
    "asymptomatic_relative_infectiousness": 0.5,
    "hospital_relative_infectiousness": 0.0,
    "immunity_duration_days": None,
    "vaccine_immunity_days": None,
}

_COVID_LIKE = {
    "r0": 2.8,
    "incubation_days": 5.0,
    "exposed_relative_infectiousness": 0.25,
    "infectious_days": 6.0,
    "asymptomatic_fraction": [0.5, 0.4, 0.3, 0.25, 0.2],
    "hospitalization_rate": [0.005, 0.03, 0.08, 0.20, 0.35],
    "hospital_days": 8.0,
    "hospital_fatality": [0.01, 0.03, 0.10, 0.20, 0.35],
}

PRESETS: dict[str, dict] = {
    "covid_like": {
        "label": "Respiratory, COVID-like (illustrative)",
        "pathogen": {**_SHARED, **_COVID_LIKE},
    },
    "flu_like": {
        "label": "Respiratory, seasonal-flu-like (illustrative)",
        "pathogen": {
            **_SHARED,
            "r0": 1.3,
            "incubation_days": 2.0,
            "exposed_relative_infectiousness": 0.2,
            "infectious_days": 4.0,
            "asymptomatic_fraction": [0.3, 0.3, 0.3, 0.3, 0.3],
            "hospitalization_rate": [0.002, 0.002, 0.005, 0.02, 0.05],
            "hospital_days": 5.0,
            "hospital_fatality": [0.005, 0.01, 0.03, 0.07, 0.12],
        },
    },
    "severe_respiratory": {
        "label": "Severe respiratory (hypothetical, illustrative)",
        "pathogen": {
            **_SHARED,
            "r0": 3.5,
            "incubation_days": 6.0,
            "exposed_relative_infectiousness": 0.5,
            "infectious_days": 7.0,
            "asymptomatic_fraction": [0.3, 0.25, 0.2, 0.15, 0.1],
            "hospitalization_rate": [0.03, 0.10, 0.25, 0.45, 0.60],
            "hospital_days": 10.0,
            "hospital_fatality": [0.10, 0.20, 0.35, 0.50, 0.60],
        },
    },
    "custom": {
        "label": "Custom (starts from COVID-like)",
        "pathogen": {**_SHARED, **_COVID_LIKE},
    },
}

# Validate presets at import time.
for _p in PRESETS.values():
    Pathogen.model_validate(_p["pathogen"])


def preset_pathogen(key: str) -> Pathogen:
    return Pathogen.model_validate(PRESETS[key]["pathogen"])
