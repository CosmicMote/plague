"""Compare mode: two runs in lock step, created by branching or from two scenarios."""

from __future__ import annotations

import numpy as np
from helpers import new_sim, recv_until, step

from plague.engine.base import MAP_METRICS


def national(client, run="a"):
    r = client.get("/api/sim/series", params={"scope": "national", "run": run})
    assert r.status_code == 200, r.text
    return r.json()["series"]


def test_run_b_requires_compare_mode(client):
    new_sim(client)
    assert client.get("/api/sim/interventions", params={"run": "b"}).status_code == 404
    assert client.post("/api/sim/compare/end", json={"keep": "a"}).status_code == 404
    assert client.get("/api/sim/interventions", params={"run": "c"}).status_code == 422
    assert client.get("/api/sim").json()["b"] is None


def test_branch_copies_state_and_steps_in_lock_step(client):
    new_sim(client)  # stochastic (deterministic defaults to False), seeded
    step(client, 20)
    r = client.post("/api/sim/branch", json={})
    assert r.status_code == 200, r.text
    b = r.json()["b"]
    assert b["branched_at"] == 20 and b["label"] == "Branch at day 20"
    assert client.post("/api/sim/branch", json={}).status_code == 409  # only two runs

    step(client, 15)
    a_series, b_series = national(client, "a"), national(client, "b")
    assert a_series["day"] == b_series["day"] == list(range(36))
    # Same state and random stream: with no changes the branch reproduces the original exactly.
    assert a_series["new_infections"] == b_series["new_infections"]
    assert a_series["D"] == b_series["D"]


def test_intervention_on_one_run_only(client):
    new_sim(client)
    step(client, 30)
    client.post("/api/sim/branch", json={"label": "Lockdown"})
    r = client.post(
        "/api/sim/interventions",
        params={"run": "b"},
        json={"type": "distancing", "params": {"contact_reduction": 0.6}},
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    assert client.get("/api/sim/interventions", params={"run": "a"}).json()["interventions"] == []
    assert [
        i["id"]
        for i in client.get("/api/sim/interventions", params={"run": "b"}).json()["interventions"]
    ] == [rec["id"]]
    # Ending it on the wrong run is a 404; on the right run it works.
    url = f"/api/sim/interventions/{rec['id']}"
    assert client.delete(url, params={"run": "a"}).status_code == 404
    step(client, 30)
    a, b = national(client, "a"), national(client, "b")
    assert sum(b["new_infections"][31:]) < 0.8 * sum(a["new_infections"][31:])
    assert client.delete(url, params={"run": "b"}).status_code == 200


def test_compare_from_two_scenarios_shares_run_settings(client):
    scen_a = {"name": "Low R0", "pathogen": {"r0": 1.8}, "run": {"start_date": "2026-12-01"}}
    scen_b = {
        "name": "High R0",
        "pathogen": {"r0": 3.0},
        # B's own run settings are ignored: it always follows A's (and A's resolved seed).
        "run": {"seed": 99, "max_days": 50, "deterministic": True, "start_date": "2030-01-01"},
    }
    r = client.post("/api/sim", json={"scenario": scen_a, "scenario_b": scen_b})
    assert r.status_code == 200, r.text
    created = r.json()
    assert created["b"]["label"] == "High R0" and created["b"]["branched_at"] is None
    assert created["b"]["resolved_seed"] == created["resolved_seed"]
    assert created["b"]["seed_county"] == created["seed_county"]
    status = client.get("/api/sim").json()
    run_b = status["b"]["scenario"]["run"]
    assert run_b == {**status["scenario"]["run"], "seed": created["resolved_seed"]}
    assert status["b"]["scenario"]["pathogen"]["r0"] == 3.0

    step(client, 60)
    a, b = national(client, "a"), national(client, "b")
    assert len(a["day"]) == len(b["day"]) == 61
    assert sum(b["new_infections"]) > sum(a["new_infections"])


def test_invalid_scenario_b_reports_prefixed_fields(client):
    r = client.post(
        "/api/sim",
        json={"scenario": {"name": "ok"}, "scenario_b": {"pathogen": {"r0": 999}}},
    )
    assert r.status_code == 400
    assert "scenario_b.pathogen.r0" in r.json()["error"]["fields"]


def test_end_compare_keeps_either_run(client):
    created = new_sim(client)
    step(client, 5)
    b_id = client.post("/api/sim/branch", json={"label": "Alt"}).json()["b"]["sim_id"]
    client.post("/api/sim/interventions", params={"run": "b"}, json={"type": "distancing"})
    step(client, 3)
    r = client.post("/api/sim/compare/end", json={"keep": "b"})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["sim_id"] == b_id and st["b"] is None and st["day"] == 8 and st["label"] == "Alt"
    assert [i["type"] for i in client.get("/api/sim/interventions").json()["interventions"]] == [
        "distancing"
    ]
    step(client, 1)  # the kept run carries on as a normal single run
    assert client.get("/api/sim").json()["day"] == 9

    created = new_sim(client)
    client.post("/api/sim/branch", json={})
    st = client.post("/api/sim/compare/end", json={"keep": "a"}).json()
    assert st["sim_id"] == created["sim_id"] and st["b"] is None


def test_export_run_b(client):
    new_sim(client)
    step(client, 3)
    client.post("/api/sim/branch", json={"label": "My branch"})
    r = client.get("/api/sim/export", params={"format": "csv", "scope": "national", "run": "b"})
    assert r.status_code == 200
    assert 'filename="my-branch-1234-national.csv"' in r.headers["content-disposition"]


def test_delete_clears_both_runs(client):
    new_sim(client)
    client.post("/api/sim/branch", json={})
    assert client.delete("/api/sim").status_code == 200
    assert client.get("/api/sim").status_code == 404
    new_sim(client)
    assert client.get("/api/sim").json()["b"] is None


def test_websocket_compare_messages(client, bundle):
    created = new_sim(client)
    step(client, 2)
    client.post("/api/sim/branch", json={"label": "B"})
    c, m = bundle.n_counties, len(MAP_METRICS)
    with client.websocket_connect("/ws/sim") as ws:
        hello = recv_until(ws, "hello")
        assert hello["b"]["label"] == "B" and hello["b"]["branched_at"] == 2
        assert hello["sim_id"] == created["sim_id"]
        history = recv_until(ws, "history")
        assert history["b"]["national"]["day"] == [0, 1, 2]
        frame = recv_until(ws, "frame")
        assert frame["runs"] == 2
        binary = ws.receive()["bytes"]
        assert len(binary) == 2 * m * c * 4  # run "a" then run "b"
        both = np.frombuffer(binary, dtype="<f4").reshape(2, m, c)
        assert np.array_equal(both[0], both[1])  # just branched: identical

        client.post("/api/sim/interventions", params={"run": "b"}, json={"type": "distancing"})
        ev = recv_until(ws, "event")
        assert ev["event"] == "intervention_started" and ev["run"] == "b"

        step(client, 1)
        frame = recv_until(ws, "frame")
        assert [p["day"] for p in frame["national_points"]] == [3]
        assert [p["day"] for p in frame["b"]["national_points"]] == [3]
        assert len(frame["b"]["states"]) == 49
        assert len(ws.receive()["bytes"]) == 2 * m * c * 4

        fips = created["seed_county"]["fips"]
        ws.send_json({"type": "select", "scope": f"county:{fips}"})
        sel = recv_until(ws, "selection")
        assert sel["b"]["series"]["day"] == [0, 1, 2, 3]

    # Back to a single run: frames lose "b" and the binary halves.
    client.post("/api/sim/compare/end", json={"keep": "a"})
    with client.websocket_connect("/ws/sim") as ws:
        assert recv_until(ws, "hello")["b"] is None
        frame = recv_until(ws, "frame")
        assert "runs" not in frame and "b" not in frame
        assert len(ws.receive()["bytes"]) == m * c * 4
