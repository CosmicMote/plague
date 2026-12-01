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
    # Historical-pathogen-like presets (docs/decisions.md). Values are rough, literature-informed
    # illustrations. The model only kills hospitalized patients, so for very deadly diseases the
    # hospitalization rate is set high and stands in for "severe illness".
    "measles_like": {
        "label": "Measles-like (illustrative)",
        "note": (
            "Extremely contagious; the herd-immunity threshold is about 93%. Try an initial immune "
            "fraction of 0.90 (roughly US vaccine coverage) and see that it still spreads."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 15.0,
            "incubation_days": 10.0,
            "exposed_relative_infectiousness": 0.0,
            "infectious_days": 8.0,
            "asymptomatic_fraction": [0.05, 0.05, 0.05, 0.05, 0.05],
            "hospitalization_rate": [0.15, 0.20, 0.25, 0.30, 0.35],
            "hospital_days": 5.0,
            "hospital_fatality": [0.005, 0.005, 0.01, 0.02, 0.03],
        },
    },
    "smallpox_like": {
        "label": "Smallpox-like (illustrative)",
        "note": (
            "Deadly, but almost no spread before symptoms, so isolation and contact tracing work "
            "well. Nobody is immune unless you set an initial immune fraction."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 5.0,
            "incubation_days": 12.0,
            "exposed_relative_infectiousness": 0.0,
            "infectious_days": 10.0,
            "asymptomatic_fraction": [0.02, 0.02, 0.02, 0.02, 0.02],
            "hospitalization_rate": [0.60, 0.55, 0.65, 0.75, 0.80],
            "hospital_days": 14.0,
            "hospital_fatality": [0.45, 0.35, 0.45, 0.60, 0.65],
        },
    },
    "sars_like": {
        "label": "SARS-2003-like (illustrative)",
        "note": (
            "Similar R0 to COVID-like, but spreads mainly after symptoms appear, so isolating "
            "symptomatic cases can contain it. Severity rises steeply with age."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 2.7,
            "incubation_days": 5.0,
            "exposed_relative_infectiousness": 0.0,
            "infectious_days": 10.0,
            "asymptomatic_fraction": [0.20, 0.05, 0.05, 0.05, 0.05],
            "hospitalization_rate": [0.20, 0.70, 0.80, 0.90, 0.90],
            "hospital_days": 20.0,
            "hospital_fatality": [0.01, 0.04, 0.15, 0.45, 0.60],
        },
    },
    "pneumonic_plague_like": {
        "label": "Pneumonic-plague-like (illustrative)",
        "note": (
            "Nearly always fatal without treatment; try the Treatment intervention. Short "
            "incubation and a short infectious period."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 1.3,
            "incubation_days": 4.0,
            "exposed_relative_infectiousness": 0.0,
            "infectious_days": 2.5,
            "asymptomatic_fraction": [0.0, 0.0, 0.0, 0.0, 0.0],
            "hospitalization_rate": [0.95, 0.95, 0.95, 0.95, 0.95],
            "hospital_days": 3.0,
            "hospital_fatality": [0.90, 0.90, 0.92, 0.95, 0.95],
        },
    },
    "flu_1918_like": {
        "label": "1918-pandemic-flu-like (illustrative)",
        "note": (
            "Unusually deadly for young adults (18–39). Compare the IFR by age below with the "
            "COVID-like preset, where risk climbs steadily with age."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 2.0,
            "incubation_days": 1.5,
            "exposed_relative_infectiousness": 0.2,
            "infectious_days": 4.0,
            "asymptomatic_fraction": [0.3, 0.3, 0.3, 0.3, 0.3],
            "hospitalization_rate": [0.03, 0.12, 0.06, 0.08, 0.10],
            "hospital_days": 7.0,
            "hospital_fatality": [0.40, 0.45, 0.35, 0.35, 0.40],
        },
    },
    "omicron_like": {
        "label": "Respiratory, Omicron-like (illustrative)",
        "note": (
            "Very fast-spreading and milder, but immunity wanes after about 6 months, so expect "
            "repeat waves. Run for 2+ years to see them."
        ),
        "pathogen": {
            **_SHARED,
            "r0": 8.0,
            "incubation_days": 3.0,
            "exposed_relative_infectiousness": 0.3,
            "infectious_days": 5.0,
            "asymptomatic_fraction": [0.6, 0.5, 0.4, 0.35, 0.3],
            "hospitalization_rate": [0.003, 0.012, 0.03, 0.08, 0.15],
            "hospital_days": 6.0,
            "hospital_fatality": [0.005, 0.02, 0.06, 0.14, 0.25],
            "immunity_duration_days": 180.0,
            "vaccine_immunity_days": 180.0,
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
