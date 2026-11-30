"""Shared test helpers."""

from __future__ import annotations

import numpy as np

from plague.data.synthetic import synthetic_bundle
from plague.engine.seir_meta import SeirMetaEngine
from plague.scenario import Scenario


def quiet_scenario(**run) -> Scenario:
    """Scenario with the public response neutralised (voluntary_max_reduction = 0)."""
    sc = Scenario()
    sc.response.voluntary_max_reduction = 0.0
    for k, v in run.items():
        setattr(sc.run, k, v)
    return sc


def homogeneous_scenario(r0: float, deterministic: bool = True) -> Scenario:
    sc = quiet_scenario(deterministic=deterministic, seed=1)
    p = sc.pathogen
    p.r0 = r0
    p.exposed_relative_infectiousness = 0.0
    p.asymptomatic_fraction = [0.0] * 5
    p.hospitalization_rate = [0.0] * 5
    p.hospital_fatality = [0.0] * 5
    p.hospital_relative_infectiousness = 0.0
    sc.population.initial_infected = 10
    return sc


def single_county_bundle(total: float = 1e7):
    return synthetic_bundle(np.full((1, 5), total / 5), np.full((5, 5), 3.0))


def run(engine: SeirMetaEngine, days: int, check: bool = False):
    results = []
    for _ in range(days):
        results.append(engine.step())
        if check:
            engine.check_invariants()
    return results
