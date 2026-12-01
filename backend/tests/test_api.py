"""API tests (spec 12, API MUST list)."""

from __future__ import annotations

import csv
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from plague.config import REPO_ROOT, Settings
from plague.engine.base import COUNTY_HISTORY_FIELDS, MAP_METRICS, POINT_FIELDS
from plague.main import create_app


@pytest.fixture(scope="module")
def app(bundle, tmp_path_factory):
    settings = Settings(
        host="127.0.0.1",
        port=0,
        data_dir=tmp_path_factory.mktemp("var"),
        log_level="warning",
        bundle_dir=REPO_ROOT / "data" / "bundle",
        frontend_dist=tmp_path_factory.mktemp("nodist"),
    )
    return create_app(settings, bundle)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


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


# ------------------------------------------------------------------ metadata


def test_meta_and_presets(client, bundle):
    m = client.get("/api/meta").json()
    assert len(m["counties"]) == bundle.n_counties
    assert len(m["states"]) == 49
    assert m["metric_names"] == MAP_METRICS
    assert set(m["intervention_catalog"]) >= {"distancing", "vaccination", "hospital_surge"}
    assert m["defaults"]["pathogen"]["r0"] == 2.5
    assert m["limits"]["speeds"] == [0.5, 1, 2, 5, 10, 20, 50]
    p = client.get("/api/presets").json()
    assert {
        "covid_like",
        "flu_like",
        "severe_respiratory",
        "measles_like",
        "smallpox_like",
        "sars_like",
        "pneumonic_plague_like",
        "flu_1918_like",
        "omicron_like",
        "custom",
    } <= set(p["presets"])
    assert list(p["presets"])[-1] == "custom"


def test_geojson_etag(client):
    r = client.get("/api/geo/counties.geojson")
    assert r.status_code == 200 and r.headers["etag"]
    r2 = client.get("/api/geo/counties.geojson", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304
    assert client.get("/api/geo/states.geojson").status_code == 200
    assert client.get("/api/geo/nope.geojson").status_code == 404


# ------------------------------------------------------------------ scenario validation, lifecycle


def test_scenario_validation_field_errors(client):
    bad = {"pathogen": {"r0": 50, "asymptomatic_fraction": [0.1, 2]}, "run": {"seed": -1}}
    r = client.post("/api/sim", json={"scenario": bad})
    assert r.status_code == 400
    fields = r.json()["error"]["fields"]
    assert "scenario.pathogen.r0" in fields
    assert any(k.startswith("scenario.pathogen.asymptomatic_fraction") for k in fields)
    assert "scenario.run.seed" in fields
    r = client.post("/api/sim", json={"scenario": {"population": {"seed_county_mode": "fips"}}})
    assert r.status_code == 400
    assert "seed_county_fips" in json.dumps(r.json())
    r = client.post("/api/sim", json={"scenario": {"bogus": 1}})
    assert r.status_code == 400 and "scenario.bogus" in r.json()["error"]["fields"]
    r = client.post("/api/sim", content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_sim_create_replace_delete(client):
    a = new_sim(client)
    assert a["status"] == "paused" and a["day"] == 0 and a["resolved_seed"] == 1234
    assert set(a["seed_county"]) >= {"index", "fips", "name", "state"}
    assert "ifr_overall" in a["derived_stats"]
    b = new_sim(client)
    assert b["sim_id"] != a["sim_id"]
    assert b["seed_county"] == a["seed_county"]  # same seed -> same county
    assert client.get("/api/sim").json()["sim_id"] == b["sim_id"]
    assert client.delete("/api/sim").status_code == 200
    assert client.get("/api/sim").status_code == 404
    assert client.post("/api/sim/control", json={"action": "play"}).status_code == 404


def test_random_seed_reported_and_fips_seed(client):
    r = client.post("/api/sim", json={"scenario": {"run": {"seed": None}}}).json()
    assert 0 <= r["resolved_seed"] < 2**63
    r = client.post(
        "/api/sim",
        json={
            "scenario": {"population": {"seed_county_mode": "fips", "seed_county_fips": "06037"}}
        },
    ).json()
    assert r["seed_county"]["fips"] == "06037"
    r = client.post(
        "/api/sim",
        json={
            "scenario": {"population": {"seed_county_mode": "fips", "seed_county_fips": "99999"}}
        },
    )
    assert r.status_code == 400


# ------------------------------------------------------------------ control


def test_control_actions(client):
    new_sim(client)
    step(client, 3)
    assert client.get("/api/sim").json()["day"] == 3
    r = client.post("/api/sim/control", json={"action": "set_speed", "ticks_per_second": 3})
    assert r.status_code == 400 and "ticks_per_second" in r.json()["error"]["fields"]
    r = client.post("/api/sim/control", json={"action": "set_speed", "ticks_per_second": 0.5})
    assert r.json()["ticks_per_second"] == 0.5
    assert client.post("/api/sim/control", json={"action": "play"}).json()["status"] == "running"
    r = client.post("/api/sim/control", json={"action": "step"})
    assert r.status_code == 409
    assert client.post("/api/sim/control", json={"action": "pause"}).json()["status"] == "paused"
    assert client.post("/api/sim/control", json={"action": "jump"}).status_code == 422


def test_max_days_ends_run(client):
    new_sim(client, run={"max_days": 2})
    step(client, 2)
    st = client.get("/api/sim").json()
    assert st["status"] == "ended" and st["day"] == 2
    assert client.post("/api/sim/control", json={"action": "step"}).status_code == 409
    assert client.post("/api/sim/control", json={"action": "play"}).status_code == 409


# ------------------------------------------------------------------ interventions


def test_intervention_lifecycle(client):
    new_sim(client, countermeasures={"vaccine_available_day": 2})
    step(client, 1)
    r = client.post(
        "/api/sim/interventions",
        json={"type": "distancing", "scope": "state:06", "params": {"contact_reduction": 0.4}},
    )
    assert r.status_code == 201
    rec = r.json()
    assert rec["started_tick"] == 1 and rec["ramp_days"] == 3 and rec["active"]
    assert rec["params"] == {"contact_reduction": 0.4, "mobility_reduction": 0.5}

    bad = client.post(
        "/api/sim/interventions", json={"type": "distancing", "params": {"contact_reduction": 2}}
    )
    assert bad.status_code == 400 and "params.contact_reduction" in bad.json()["error"]["fields"]
    assert (
        client.post(
            "/api/sim/interventions", json={"type": "distancing", "scope": "state:00"}
        ).status_code
        == 400
    )

    step(client, 1)
    r = client.patch(
        f"/api/sim/interventions/{rec['id']}", json={"params": {"contact_reduction": 0.7}}
    )
    assert r.status_code == 200
    new = r.json()
    assert new["replaces"] == rec["id"] and new["params"]["contact_reduction"] == 0.7
    assert new["started_tick"] == 2
    log = client.get("/api/sim/interventions").json()["interventions"]
    old = next(x for x in log if x["id"] == rec["id"])
    assert old["ended_tick"] == 2 and not old["active"]

    assert (
        client.patch(f"/api/sim/interventions/{rec['id']}", json={"params": {}}).status_code == 409
    )
    assert client.delete(f"/api/sim/interventions/{new['id']}").json()["ended_tick"] == 2
    assert client.delete(f"/api/sim/interventions/{new['id']}").status_code == 409
    assert client.delete("/api/sim/interventions/does-not-exist").status_code == 404


def test_vaccination_gating_409(client):
    new_sim(client, countermeasures={"vaccine_available_day": 2})
    r = client.post("/api/sim/interventions", json={"type": "vaccination"})
    assert r.status_code == 409 and "day 2" in r.json()["error"]["message"]
    step(client, 2)
    assert client.post("/api/sim/interventions", json={"type": "vaccination"}).status_code == 201
    new_sim(client)
    r = client.post("/api/sim/interventions", json={"type": "treatment"})
    assert r.status_code == 409 and "not available" in r.json()["error"]["message"]


def test_contact_tracing_warning(client):
    new_sim(client)
    r = client.post("/api/sim/interventions", json={"type": "contact_tracing", "scope": "state:36"})
    assert r.json()["warnings"]
    client.post("/api/sim/interventions", json={"type": "testing_isolation"})
    r = client.post("/api/sim/interventions", json={"type": "contact_tracing", "scope": "state:36"})
    assert r.json()["warnings"] == []


def test_reproducible_via_api(client):
    def run_once():
        new_sim(client)
        step(client, 5)
        client.post("/api/sim/interventions", json={"type": "distancing"})
        step(client, 20)
        return client.get("/api/sim/series?scope=national").json()["series"]

    a, b = run_once(), run_once()
    assert a == b


# ------------------------------------------------------------------ series and export


def test_series_scopes(client):
    new_sim(client)
    step(client, 4)
    nat = client.get("/api/sim/series?scope=national").json()["series"]
    assert nat["day"] == [0, 1, 2, 3, 4] and set(POINT_FIELDS) <= set(nat)
    st = client.get("/api/sim/series?scope=state:06").json()["series"]
    assert "r_eff" not in st and len(st["S"]) == 5 and st["population"][0] > 1e7
    co = client.get("/api/sim/series?scope=county:06037").json()["series"]
    assert set(COUNTY_HISTORY_FIELDS) <= set(co) and len(co["day"]) == 5
    assert client.get("/api/sim/series?scope=county:1").status_code == 400


def test_exports(client, bundle):
    new_sim(client)
    step(client, 3)
    client.post("/api/sim/interventions", json={"type": "distancing"})
    r = client.get("/api/sim/export?format=csv&scope=national")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    lines = r.text.splitlines()
    assert lines[0].startswith("# plague export") and "resolved_seed=1234" in lines[0]
    rows = list(csv.reader(io.StringIO("\n".join(lines[1:]))))
    assert rows[0][:3] == ["day", "date", "S"] and len(rows) == 1 + 4

    r = client.get("/api/sim/export?format=csv&scope=states")
    rows = list(csv.reader(io.StringIO("\n".join(r.text.splitlines()[1:]))))
    assert rows[0][:4] == ["day", "date", "state_fips", "state_abbr"] and len(rows) == 1 + 4 * 49

    r = client.get("/api/sim/export?format=csv&scope=counties")
    rows = list(csv.reader(io.StringIO("\n".join(r.text.splitlines()[1:]))))
    assert rows[0] == ["day", "county_fips", *COUNTY_HISTORY_FIELDS]
    assert len(rows) == 1 + 4 * bundle.n_counties

    r = client.get("/api/sim/export?format=json&scope=states")
    run = r.json()
    assert set(run) >= {
        "schema_version", "bundle_version", "scenario", "resolved_seed", "seed_county",
        "intervention_log", "series",
    }  # fmt: skip
    assert run["resolved_seed"] == 1234 and len(run["intervention_log"]) == 1
    assert run["intervention_log"][0]["started_tick"] == 3
    assert len(run["series"]["national"]["day"]) == 4 and len(run["series"]["states"]) == 49

    r = client.get("/api/sim/export?format=json&scope=counties")
    run = r.json()
    assert len(run["series"]["counties"]["data"]) == bundle.n_counties
    assert client.get("/api/sim/export?format=xml").status_code == 422


# ------------------------------------------------------------------ saved scenarios


def test_scenario_store(client):
    sc = {"name": "My Scenario!!", "pathogen": {"r0": 3.0}}
    r = client.put("/api/scenarios/My Scenario!!", json=sc)
    assert r.status_code == 200 and r.json()["slug"] == "my-scenario"
    listed = client.get("/api/scenarios").json()["scenarios"]
    assert any(s["slug"] == "my-scenario" and s["name"] == "My Scenario!!" for s in listed)
    got = client.get("/api/scenarios/my-scenario").json()
    assert got["pathogen"]["r0"] == 3.0
    r = client.put("/api/scenarios/x", json={"pathogen": {"r0": 99}})
    assert r.status_code == 400 and "pathogen.r0" in r.json()["error"]["fields"]
    assert client.put("/api/scenarios/!!!", json={}).status_code == 400
    # Traversal attempts are reduced to a safe slug inside the scenarios directory.
    r = client.put("/api/scenarios/..%2F..%2Fetc", json={})
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert r.json()["path"] == "scenarios/etc.json"
    assert client.delete("/api/scenarios/my-scenario").status_code == 200
    assert client.get("/api/scenarios/my-scenario").status_code == 404
    assert client.delete("/api/scenarios/my-scenario").status_code == 404


# ------------------------------------------------------------------ websocket


def _recv_until(ws, type_, limit=50):
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("text"):
            data = json.loads(msg["text"])
            if data["type"] == type_:
                return data
    raise AssertionError(f"no {type_} message")


def test_websocket_handshake_and_frames(client, app, bundle):
    with client.websocket_connect("/ws/sim") as ws:
        hello = _recv_until(ws, "hello")
        assert hello["sim_id"] is None and hello["status"] == "idle"

    created = new_sim(client)
    with client.websocket_connect("/ws/sim") as ws:
        hello = _recv_until(ws, "hello")
        assert hello["sim_id"] == created["sim_id"] and hello["resolved_seed"] == 1234
        assert hello["seed_county"] == created["seed_county"]
        history = _recv_until(ws, "history")
        assert history["national"]["day"] == [0] and history["selection_scope"] == "national"
        frame = _recv_until(ws, "frame")
        binary = ws.receive()["bytes"]
        c = bundle.n_counties
        assert len(binary) == len(MAP_METRICS) * c * 4
        metrics = np.frombuffer(binary, dtype="<f4").reshape(len(MAP_METRICS), c)  # metric-major
        seed = created["seed_county"]["index"]
        pop = bundle.county_pop[seed]
        assert metrics[0, seed] == pytest.approx(10 / pop * 1e5, rel=1e-5)  # 10 initial E
        assert metrics[0].sum() == pytest.approx(metrics[0, seed])
        assert frame["day"] == 0

        step(client, 1)
        frame = _recv_until(ws, "frame")
        assert [p["day"] for p in frame["national_points"]] == [1]
        assert len(frame["states"]) == 49
        assert len(ws.receive()["bytes"]) == len(MAP_METRICS) * c * 4

        fips = created["seed_county"]["fips"]
        ws.send_json({"type": "select", "scope": f"county:{fips}"})
        sel = _recv_until(ws, "selection")
        assert sel["scope"] == f"county:{fips}" and sel["series"]["day"] == [0, 1]
        step(client, 1)
        frame = _recv_until(ws, "frame")
        assert frame["selection_scope"] == f"county:{fips}"
        assert frame["selection_points"][0]["day"] == 2
        assert "active_infections" in frame["selection_points"][0]
        ws.receive()  # binary

        client.post("/api/sim/interventions", json={"type": "distancing"})
        ev = _recv_until(ws, "event")
        assert ev["event"] == "intervention_started" and ev["intervention"]["type"] == "distancing"
