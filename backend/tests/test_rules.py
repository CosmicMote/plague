"""Automatic intervention rules (plague.engine.rules) in the engine and through the API."""

from __future__ import annotations

import numpy as np
import pytest
from helpers import new_sim, quiet_scenario, recv_until, step
from test_interventions import multi_state_bundle

from plague.engine.interventions import InterventionError
from plague.engine.rules import ACTIVE, ARMED, DONE
from plague.engine.seir_meta import SeirMetaEngine
from plague.presets import preset_pathogen


def engine(deterministic: bool = True, **countermeasures) -> SeirMetaEngine:
    sc = quiet_scenario(deterministic=deterministic, seed=9)
    sc.pathogen = preset_pathogen("severe_respiratory")
    sc.population.initial_infected = 200
    for k, v in countermeasures.items():
        setattr(sc.countermeasures, k, v)
    eng = SeirMetaEngine()
    eng.initialize(sc, multi_state_bundle())
    return eng


def run_until(eng: SeirMetaEngine, days: int) -> list[dict]:
    events: list[dict] = []
    for _ in range(days):
        events.extend(eng.step().events)
    return events


def rule_records(eng: SeirMetaEngine, rule_id: str):
    return [r for r in eng.interventions if r.rule_id == rule_id]


def test_day_rule_starts_on_its_day_and_ends_after_n_days():
    eng = engine()
    rule, events = eng.add_rule("r1", {"type": "distancing", "start_day": 5, "end_after_days": 10})
    assert events == [] and rule.units["national"].status == ARMED
    events = run_until(eng, 20)
    (rec,) = rule_records(eng, "r1")
    assert (rec.started_tick, rec.ended_tick, rec.scope) == (5, 15, "national")
    assert rec.params["contact_reduction"] == 0.5  # catalog defaults filled in
    fired = [e for e in events if e["type"] == "rule_fired"]
    assert [(e["day"], e["started"], e["ended"]) for e in fired] == [
        (5, ["national"], []),
        (15, [], ["national"]),
    ]
    assert rule.units["national"].status == DONE


def test_day_rule_for_today_acts_when_added():
    eng = engine()
    run_until(eng, 3)
    rule, events = eng.add_rule("now", {"type": "travel_restriction", "start_day": 3})
    assert [e["type"] for e in events] == ["intervention_started", "rule_fired"]
    assert rule_records(eng, "now")[0].started_tick == 3


def test_metric_rule_with_hysteresis_and_repeat():
    """Start when hospitalized passes the threshold, end when it falls below the lower one."""
    eng = engine()
    eng.add_rule(
        "h",
        {
            "type": "distancing",
            "start_metric": "hospitalized_per_100k",
            "start_above": 20,
            "end_metric": "hospitalized_per_100k",
            "end_below": 5,
            "repeat": True,
        },
    )
    hosp = []
    for _ in range(400):
        eng.step()
        hosp.append(eng._rule_metric("hospitalized_per_100k")[-1])
    recs = rule_records(eng, "h")
    assert recs, "the rule never fired"
    for r in recs:
        assert hosp[r.started_tick - 1] > 20  # the day it started, the metric was above
        if r.ended_tick is not None:
            assert hosp[r.ended_tick - 1] < 5
    # Never two of the rule's interventions at once in the same area.
    spans = sorted((r.started_tick, r.ended_tick or 10**9) for r in recs)
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:], strict=False))


def test_each_state_rule_acts_per_state():
    eng = engine()
    rule, _ = eng.add_rule(
        "each",
        {
            "type": "distancing",
            "scope": "each_state",
            "start_metric": "active_per_100k",
            "start_above": 50,
        },
    )
    assert set(rule.units) == {"01", "02"}
    run_until(eng, 200)
    recs = rule_records(eng, "each")
    assert sorted(r.scope for r in recs) == ["state:01", "state:02"]
    starts = {r.scope: r.started_tick for r in recs}
    active = eng.state_series("01")["active_infections"] / eng.state_pop0[0] * 1e5
    assert active[starts["state:01"]] > 50 and active[starts["state:01"] - 1] <= 50


def test_user_ending_a_rule_intervention_stops_the_rule_there():
    eng = engine()
    rule, _ = eng.add_rule(
        "x",
        {
            "type": "distancing",
            "start_metric": "active_per_100k",
            "start_above": 1,
            "end_metric": "active_per_100k",
            "end_below": 0.5,
            "repeat": True,
        },
    )
    run_until(eng, 30)
    unit = rule.units["national"]
    assert unit.status == ACTIVE
    v = eng.rules_version
    eng.end_intervention(unit.intervention_id)
    assert unit.status == DONE and eng.rules_version > v
    run_until(eng, 30)
    assert len(rule_records(eng, "x")) == 1  # not restarted although still above the threshold


def test_unavailable_intervention_waits_until_available():
    eng = engine(vaccine_available_day=12)
    rule, _ = eng.add_rule("v", {"type": "vaccination", "start_day": 4})
    run_until(eng, 6)
    assert rule.units["national"].status == ARMED
    assert "day 12" in (rule.units["national"].waiting or "")
    run_until(eng, 10)
    (rec,) = rule_records(eng, "v")
    assert rec.started_tick == 12 and rule.units["national"].waiting is None


@pytest.mark.parametrize(
    "spec, field",
    [
        ({"type": "distancing"}, "start"),
        (
            {
                "type": "distancing",
                "start_day": 1,
                "start_metric": "active_per_100k",
                "start_above": 1,
            },
            "start",
        ),
        ({"type": "distancing", "start_metric": "nope", "start_above": 1}, "start_metric"),
        ({"type": "distancing", "start_metric": "active_per_100k"}, "start_above"),
        (
            {
                "type": "distancing",
                "start_metric": "active_per_100k",
                "start_above": 10,
                "end_metric": "active_per_100k",
                "end_below": 10,
            },
            "end_below",
        ),
        ({"type": "distancing", "start_day": 3, "end_after_days": 5, "repeat": True}, "repeat"),
        (
            {
                "type": "distancing",
                "start_metric": "active_per_100k",
                "start_above": 1,
                "repeat": True,
            },
            "repeat",
        ),
        (
            {"type": "distancing", "start_day": 0, "params": {"contact_reduction": 5}},
            "params.contact_reduction",
        ),
        ({"type": "warp_drive", "start_day": 0}, "type"),
    ],
)
def test_rule_validation(spec, field):
    eng = engine()
    with pytest.raises(InterventionError) as e:
        eng.add_rule("bad", spec)
    assert field in e.value.fields
    assert eng.rules == []


def test_rule_start_day_in_the_past_is_rejected():
    eng = engine()
    run_until(eng, 5)
    with pytest.raises(InterventionError) as e:
        eng.add_rule("late", {"type": "distancing", "start_day": 4})
    assert "start_day" in e.value.fields


def test_branched_run_inherits_rules_and_reproduces():
    """A clone carries the rules and their per-area state; stepping both gives identical runs."""
    a = engine(deterministic=False)
    a.add_rule(
        "r",
        {
            "type": "distancing",
            "scope": "each_state",
            "start_metric": "new_infections_per_100k",
            "start_above": 5,
            "end_after_days": 20,
            "repeat": True,
        },
    )
    run_until(a, 25)
    b = a.clone()
    run_until(a, 150)
    run_until(b, 150)
    assert np.array_equal(a.x, b.x)
    assert [r.to_dict() for r in a.interventions] == [r.to_dict() for r in b.interventions]
    assert [r.to_dict() for r in a.rules] == [r.to_dict() for r in b.rules]
    assert len(rule_records(a, "r")) >= 2


def test_removed_rule_stops_but_its_intervention_keeps_running():
    eng = engine()
    eng.add_rule("r", {"type": "distancing", "start_day": 2, "end_after_days": 5})
    run_until(eng, 3)
    eng.remove_rule("r")
    run_until(eng, 10)
    (rec,) = rule_records(eng, "r")
    assert rec.ended_tick is None
    with pytest.raises(InterventionError):
        eng.remove_rule("r")
    # Or end them along with the rule.
    eng.add_rule("s", {"type": "travel_restriction", "start_day": 13})
    run_until(eng, 2)
    _, ended = eng.remove_rule("s", end_interventions=True)
    assert [r.rule_id for r in ended] == ["s"] and ended[0].ended_tick == 15


# ------------------------------------------------------------------ API


def test_rules_api_and_events(client):
    new_sim(client)
    meta = client.get("/api/meta").json()
    assert "hospital_occupancy" in meta["rule_metrics"]
    with client.websocket_connect("/ws/sim") as ws:
        recv_until(ws, "hello")
        r = client.post(
            "/api/sim/rules",
            json={"type": "distancing", "scope": "each_state", "start_day": 2, "end_after_days": 3},
        )
        assert r.status_code == 201, r.text
        rule = r.json()
        assert len(rule["units"]) == 49 and rule["units"]["06"]["status"] == "armed"
        ev = recv_until(ws, "event")
        assert ev["event"] == "rules" and ev["rules"][0]["id"] == rule["id"]

        step(client, 2)
        started = []
        while True:
            ev = recv_until(ws, "event")
            if ev["event"] == "intervention_started":
                started.append(ev["intervention"])
            if ev["event"] == "rule_fired":
                break
        assert len(started) == 49 and all(i["rule_id"] == rule["id"] for i in started)
        assert started[0]["active"] is True and "warnings" in started[0]
        assert ev["started"][0] == "01" and ev["day"] == 2

    listed = client.get("/api/sim/rules").json()["rules"]
    assert listed[0]["units"]["06"]["status"] == "active"
    bad = client.post(
        "/api/sim/rules", json={"type": "distancing", "start_metric": "x", "start_above": 1}
    )
    assert bad.status_code == 400 and "start_metric" in bad.json()["error"]["fields"]
    assert client.delete(f"/api/sim/rules/{rule['id']}?end_interventions=true").status_code == 200
    ints = client.get("/api/sim/interventions").json()["interventions"]
    assert ints and all(not i["active"] for i in ints if i["rule_id"] == rule["id"])
    assert client.get("/api/sim/rules").json()["rules"] == []
    assert client.delete(f"/api/sim/rules/{rule['id']}").status_code == 404
    export = client.get("/api/sim/export?format=json&scope=national").json()
    assert any(i["rule_id"] == rule["id"] for i in export["intervention_log"])
    assert export["rules"] == []  # removed above; the log keeps what it did
