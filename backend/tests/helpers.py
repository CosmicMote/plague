"""Shared test helpers."""

from __future__ import annotations

import json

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


# ------------------------------------------------------------------ API helpers


def new_sim(client, **overrides):
    scenario = {"name": "API test", "run": {"seed": 1234, "start_date": "2026-12-01"}}
    for k, v in overrides.items():
        scenario.setdefault(k, {}).update(v) if isinstance(v, dict) else scenario.update({k: v})
    r = client.post("/api/sim", json={"scenario": scenario})
    assert r.status_code == 200, r.text
    return r.json()


def step(client, n=1):
    for _ in range(n):
        assert client.post("/api/sim/control", json={"action": "step"}).status_code == 200


def recv_until(ws, type_, limit=50):
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("text"):
            data = json.loads(msg["text"])
            if data["type"] == type_:
                return data
    raise AssertionError(f"no {type_} message")
