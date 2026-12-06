"""SimRunner: owns the active simulation, paces ticks, and fans frames out to clients.

Compare mode: besides the primary run "a" there may be a second run "b", created either from a
second scenario or by branching run "a" at its current tick. Both runs share one clock: they are
stepped together, and status and speed belong to the session (stored on run "a"). Single-run
behaviour and messages are unchanged; run "b" appears only as an extra ``b`` member.

Rules (spec 4, 8.4):
- The engine only knows ticks. The runner calls ``engine.step()`` in a worker thread, scheduling
  the next tick relative to the previous tick's start and never overlapping steps. Ticks are
  never skipped.
- Every engine access goes through ``self.lock``, so interventions are applied between steps
  (at tick boundaries) and take effect from the next step.
- Frames are coalesced per client to at most ``MAX_FPS``: national/selection points carry every
  tick since that client's last frame; the binary county metrics carry only the latest tick.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from fastapi import WebSocket

from plague.data.bundle import Bundle
from plague.engine.base import (
    COUNTY_HISTORY_FIELDS,
    MAP_METRICS,
    Engine,
    InterventionRecord,
    RunInfo,
    StepResult,
    age_point,
)
from plague.engine.interventions import InterventionError, has_overlapping_testing
from plague.engine.seir_meta import SeirMetaEngine
from plague.export import jsonable
from plague.scenario import Scenario

log = logging.getLogger("plague.runner")

SPEEDS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0)
DEFAULT_SPEED = 2.0
MAX_FPS = 30.0
RUNS = ("a", "b")


class RunnerError(Exception):
    """Maps to an HTTP error: code in {"validation", "not_found", "conflict"}."""

    def __init__(self, code: str, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields or {}


@dataclass
class Sim:
    id: str
    scenario: Scenario
    engine: Engine
    info: RunInfo
    seed_county: dict[str, Any]
    status: str = "paused"  # session status; only meaningful on run "a"
    speed: float = DEFAULT_SPEED  # session speed; only meaningful on run "a"
    created_at: str = ""
    label: str = ""
    branched_at: int | None = None  # tick at which run "b" was branched from run "a"
    rules_sent: int = 0  # engine.rules_version last broadcast to clients


@dataclass(eq=False)
class Client:
    ws: WebSocket
    scope: str = "national"
    national_points: list[dict] = field(default_factory=list)
    selection_points: list[dict] = field(default_factory=list)
    b_national_points: list[dict] = field(default_factory=list)
    b_selection_points: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)  # hello/history/event, sent before frames
    frame_due: bool = False
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    closed: bool = False


class SimRunner:
    def __init__(self, bundle: Bundle, engine_factory: Callable[[], Engine] = SeirMetaEngine):
        self.bundle = bundle
        self.engine_factory = engine_factory
        self.sim: Sim | None = None  # run "a"
        self.sim_b: Sim | None = None  # run "b" (compare mode)
        self.lock = asyncio.Lock()
        self.clients: set[Client] = set()
        self._loop_task: asyncio.Task | None = None
        self._loop_wake = asyncio.Event()
        self.latest_metrics: np.ndarray | None = None
        self.latest_states: dict[str, dict] = {}
        self.latest_metrics_b: np.ndarray | None = None
        self.latest_states_b: dict[str, dict] = {}
        self.state_fips = set(bundle.state_fips_list)

    # ------------------------------------------------------------------ lifecycle

    async def _make_sim(self, scenario: Scenario, field_prefix: str = "") -> Sim:
        engine = self.engine_factory()
        try:
            info = await asyncio.to_thread(engine.initialize, scenario, self.bundle)
        except ValueError as e:
            raise RunnerError("validation", f"{field_prefix}{e}") from e
        c = self.bundle.counties[info.seed_county_index]
        return Sim(
            id=str(uuid.uuid4()),
            scenario=scenario,
            engine=engine,
            info=info,
            seed_county={
                "index": c.index,
                "fips": c.fips,
                "name": c.name,
                "state": c.state_abbr,
                "state_fips": c.state_fips,
            },
            created_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            label=scenario.name,
        )

    async def create(self, scenario: Scenario, scenario_b: Scenario | None = None) -> dict:
        """Start a run, or (with ``scenario_b``) a comparison of two runs from day 0.

        Run "b" always shares run "a"'s run settings (start date, length, deterministic) and its
        resolved seed, so the runs stay in lock step and differ only by scenario, not by chance.
        """
        await self._stop_loop()
        sim = await self._make_sim(scenario)
        sim_b = None
        if scenario_b is not None:
            scenario_b = scenario_b.model_copy(deep=True)
            scenario_b.run = scenario.run.model_copy(
                update={"seed": sim.info.resolved_seed}, deep=True
            )
            sim_b = await self._make_sim(scenario_b, "scenario B: ")
        async with self.lock:
            self.sim, self.sim_b = sim, sim_b
            result = sim.engine.current_result()
            self.latest_metrics = result.county_metrics
            self.latest_states = result.states
            if sim_b is not None:
                result_b = sim_b.engine.current_result()
                self.latest_metrics_b = result_b.county_metrics
                self.latest_states_b = result_b.states
            else:
                self.latest_metrics_b, self.latest_states_b = None, {}
        log.info(
            "sim_created sim_id=%s seed=%s seed_county=%s name=%r deterministic=%s compare=%s",
            sim.id,
            sim.info.resolved_seed,
            sim.seed_county["fips"],
            scenario.name,
            scenario.run.deterministic,
            sim_b is not None,
        )
        await self._resync_all()
        return self.create_response()

    async def branch(self, label: str | None = None) -> dict:
        """Start compare mode by copying run "a" at its current tick into run "b"."""
        sim = self._require()
        if self.sim_b is not None:
            raise RunnerError("conflict", "a comparison is already running; end it first")
        async with self.lock:
            tick = sim.engine.tick
            engine = await asyncio.to_thread(sim.engine.clone)
            self.sim_b = Sim(
                id=str(uuid.uuid4()),
                scenario=sim.scenario.model_copy(deep=True),
                engine=engine,
                info=sim.info,
                seed_county=sim.seed_county,
                created_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                label=(label or "").strip() or f"Branch at day {tick}",
                branched_at=tick,
            )
            if not sim.label:
                sim.label = "Original"
            self.latest_metrics_b = self.latest_metrics
            self.latest_states_b = self.latest_states
        log.info("sim_branched sim_id=%s day=%s label=%r", sim.id, tick, self.sim_b.label)
        await self._resync_all()
        return self.create_response()

    async def end_compare(self, keep: str = "a") -> dict:
        """Leave compare mode, keeping run "a" or run "b" as the single run."""
        self._require()
        if self.sim_b is None:
            raise RunnerError("not_found", "no comparison is running")
        if keep not in RUNS:
            raise RunnerError("validation", "keep must be 'a' or 'b'", {"keep": "invalid"})
        was_running = self.sim is not None and self.sim.status == "running"
        await self._stop_loop()
        async with self.lock:
            a, b = self.sim, self.sim_b
            assert a is not None and b is not None
            if keep == "b":
                b.status, b.speed = a.status, a.speed
                self.sim = b
                self.latest_metrics = self.latest_metrics_b
                self.latest_states = self.latest_states_b
            self.sim_b = None
            self.latest_metrics_b, self.latest_states_b = None, {}
        log.info("compare_ended keep=%s", keep)
        if was_running and self.sim is not None:
            self.sim.status = "running"
            self._start_loop()
        await self._resync_all()
        return self.status()

    def create_response(self) -> dict:
        sim = self._require()
        out = {
            "sim_id": sim.id,
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "derived_stats": sim.info.derived_stats,
            "status": sim.status,
            "day": sim.engine.tick,
        }
        if self.sim_b is not None:
            b = self.sim_b
            out["b"] = {
                "sim_id": b.id,
                "label": b.label,
                "branched_at": b.branched_at,
                "resolved_seed": b.info.resolved_seed,
                "seed_county": b.seed_county,
                "derived_stats": b.info.derived_stats,
            }
        return out

    async def delete(self) -> None:
        self._require()
        await self._stop_loop()
        async with self.lock:
            sim_id = self.sim.id if self.sim else None
            self.sim = None
            self.sim_b = None
            self.latest_metrics = None
            self.latest_states = {}
            self.latest_metrics_b = None
            self.latest_states_b = {}
        log.info("sim_deleted sim_id=%s", sim_id)
        await self._resync_all()

    async def shutdown(self) -> None:
        await self._stop_loop()
        for client in list(self.clients):
            await self.disconnect(client)

    def _require(self) -> Sim:
        if self.sim is None:
            raise RunnerError("not_found", "no simulation; create one with POST /api/sim")
        return self.sim

    def sim_for(self, run: str) -> Sim:
        """The Sim for run "a" or "b"."""
        if run not in RUNS:
            raise RunnerError("validation", "run must be 'a' or 'b'", {"run": "invalid"})
        sim = self._require()
        if run == "b":
            if self.sim_b is None:
                raise RunnerError("not_found", "no comparison run; branch or start a comparison")
            return self.sim_b
        return sim

    def _runs(self) -> list[tuple[str, Sim]]:
        out = [("a", self.sim)] if self.sim is not None else []
        if self.sim_b is not None:
            out.append(("b", self.sim_b))
        return out  # type: ignore[return-value]

    def status(self) -> dict:
        if self.sim is None:
            return {"sim_id": None, "status": "idle"}
        sim = self.sim
        eng = sim.engine
        return {
            "sim_id": sim.id,
            "status": sim.status,
            "day": eng.tick,
            "date": (sim.scenario.run.start_date + dt.timedelta(days=eng.tick)).isoformat(),
            "ticks_per_second": sim.speed,
            "outbreak_over": bool(getattr(eng, "outbreak_over", False)),
            "max_days": sim.scenario.run.max_days,
            "scenario": sim.scenario.model_dump(mode="json"),
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "derived_stats": sim.info.derived_stats,
            "created_at": sim.created_at,
            "label": sim.label,
            "b": self._run_info(self.sim_b) if self.sim_b is not None else None,
        }

    def _run_info(self, sim: Sim) -> dict:
        """Per-run details (everything that is not session-level)."""
        return {
            "sim_id": sim.id,
            "label": sim.label,
            "branched_at": sim.branched_at,
            "scenario": sim.scenario.model_dump(mode="json"),
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "derived_stats": sim.info.derived_stats,
            "outbreak_over": bool(getattr(sim.engine, "outbreak_over", False)),
            "interventions": [self._record_out(sim, r) for r in sim.engine.interventions],
            "rules": self._rules_out(sim),
        }

    # ------------------------------------------------------------------ control

    async def control(self, action: str, ticks_per_second: float | None = None) -> dict:
        sim = self._require()
        if action == "play":
            if sim.status == "ended":
                raise RunnerError("conflict", "simulation has reached max_days")
            if sim.status != "running":
                sim.status = "running"
                self._start_loop()
                self._broadcast_event({"type": "status", "status": "running"})
        elif action == "pause":
            if sim.status == "running":
                sim.status = "paused"
                self._loop_wake.set()
                self._broadcast_event({"type": "status", "status": "paused"})
        elif action == "step":
            if sim.status != "paused":
                raise RunnerError(
                    "conflict", f"step is only allowed while paused (status: {sim.status})"
                )
            await self._do_step(sim)
        elif action == "set_speed":
            if ticks_per_second is None or float(ticks_per_second) not in SPEEDS:
                raise RunnerError(
                    "validation",
                    f"ticks_per_second must be one of {list(SPEEDS)}",
                    {"ticks_per_second": "invalid speed"},
                )
            sim.speed = float(ticks_per_second)
            self._loop_wake.set()
            self._broadcast_event({"type": "speed", "ticks_per_second": sim.speed})
        else:
            raise RunnerError("validation", f"unknown action {action!r}", {"action": "unknown"})
        log.info(
            "control action=%s status=%s day=%s speed=%s",
            action,
            sim.status,
            sim.engine.tick,
            sim.speed,
        )
        return self.status()

    def _start_loop(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_wake.clear()
            self._loop_task = asyncio.create_task(self._run_loop())

    async def _stop_loop(self) -> None:
        if self.sim is not None and self.sim.status == "running":
            self.sim.status = "paused"
        self._loop_wake.set()
        task = self._loop_task
        if task is not None and not task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._loop_task = None

    async def _run_loop(self) -> None:
        sim = self.sim
        loop = asyncio.get_running_loop()
        try:
            while sim is self.sim and sim is not None and sim.status == "running":
                started = loop.time()
                await self._do_step(sim)
                if sim.status != "running":
                    break
                delay = 1.0 / sim.speed - (loop.time() - started)
                if delay > 0:
                    self._loop_wake.clear()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._loop_wake.wait(), timeout=delay)
                else:
                    await asyncio.sleep(0)  # let frames and requests through
        except Exception:  # noqa: BLE001 - report engine failures to clients and pause
            log.exception("run_loop_failed")
            if sim is not None:
                sim.status = "paused"
            self._broadcast_event({"type": "error", "message": "simulation step failed; paused"})

    async def _do_step(self, sim: Sim) -> None:
        """Advance every run by one tick (lock step). ``sim`` is run "a", which holds the
        session status."""
        async with self.lock:
            if sim is not self.sim:
                return
            max_days = sim.scenario.run.max_days
            if sim.engine.tick >= max_days:
                sim.status = "ended"
                return
            runs = self._runs()
            results: list[StepResult] = await asyncio.to_thread(
                lambda: [s.engine.step() for _, s in runs]
            )
            events: list[dict] = []
            for (key, s), result in zip(runs, results, strict=True):
                result.events = [self._enrich(s, e) for e in result.events]
                self._publish(key, s, result)
                events.extend({**e, "run": key} for e in result.events)
                events.extend(self._rules_changed(key, s))
            if sim.engine.tick >= max_days:
                sim.status = "ended"
                events.append({"type": "max_days_reached", "day": sim.engine.tick})
                events.append({"type": "status", "status": "ended"})
            elif any(e["type"] == "outbreak_ended" for e in events) and all(
                getattr(s.engine, "outbreak_over", False) for _, s in runs
            ):
                # Pause once every run's outbreak is over.
                if sim.status == "running":
                    sim.status = "paused"
                    events.append({"type": "status", "status": "paused"})
        for ev in events:
            self._broadcast_event(ev)
            log.info("event type=%s run=%s day=%s", ev["type"], ev.get("run"), sim.engine.tick)

    # ------------------------------------------------------------------ interventions

    async def add_intervention(
        self,
        type_: str,
        scope: str,
        params: dict | None,
        ramp_days: float | None,
        replaces=None,
        run: str = "a",
    ) -> dict:
        sim = self.sim_for(run)
        async with self.lock:
            rec = InterventionRecord(
                id=str(uuid.uuid4()),
                type=type_,
                scope=scope,
                params=dict(params or {}),
                ramp_days=ramp_days,  # type: ignore[arg-type]  # validated by the engine
                started_tick=sim.engine.tick,
                replaces=replaces,
            )
            try:
                sim.engine.apply_intervention(rec)
            except InterventionError as e:
                raise self._map(e) from e
            out = self._record_out(sim, rec)
        log.info(
            "intervention_started id=%s run=%s type=%s scope=%s day=%s",
            rec.id,
            run,
            type_,
            scope,
            rec.started_tick,
        )
        self._broadcast_event({"type": "intervention_started", "intervention": out, "run": run})
        return out

    async def end_intervention(self, intervention_id: str, run: str = "a") -> dict:
        sim = self.sim_for(run)
        async with self.lock:
            try:
                sim.engine.end_intervention(intervention_id)
            except InterventionError as e:
                raise self._map(e) from e
            rec = self._find(sim, intervention_id)
            out = self._record_out(sim, rec)
            rules_events = self._rules_changed(run, sim)  # ending a rule's intervention stops it
        log.info("intervention_ended id=%s run=%s day=%s", intervention_id, run, rec.ended_tick)
        self._broadcast_event({"type": "intervention_ended", "intervention": out, "run": run})
        for ev in rules_events:
            self._broadcast_event(ev)
        return out

    async def modify_intervention(
        self, intervention_id: str, changes: dict, run: str = "a"
    ) -> dict:
        sim = self.sim_for(run)
        async with self.lock:
            old = self._find(sim, intervention_id)
            if old.ended_tick is not None:
                raise RunnerError("conflict", "intervention has already ended")
            params = {**old.params, **(changes.get("params") or {})}
            scope = changes.get("scope") or old.scope
            ramp = changes.get("ramp_days", old.ramp_days)
            # Validate the replacement before ending the old record.
            from plague.engine.interventions import validate

            try:
                validate(old.type, scope, params, ramp, self.state_fips)
            except InterventionError as e:
                raise self._map(e) from e
        await self.end_intervention(intervention_id, run)
        return await self.add_intervention(
            old.type, scope, params, ramp, replaces=intervention_id, run=run
        )

    # ------------------------------------------------------------------ rules

    async def add_rule(self, spec: dict, run: str = "a") -> dict:
        sim = self.sim_for(run)
        async with self.lock:
            try:
                rule, engine_events = sim.engine.add_rule(uuid.uuid4().hex[:12], spec)
            except InterventionError as e:
                raise self._map(e) from e
            events = [{**self._enrich(sim, e), "run": run} for e in engine_events]
            events.extend(self._rules_changed(run, sim))
            out = rule.to_dict()
        log.info("rule_added id=%s run=%s type=%s scope=%s", rule.id, run, rule.type, rule.scope)
        for ev in events:
            self._broadcast_event(ev)
        return out

    async def remove_rule(
        self, rule_id: str, run: str = "a", end_interventions: bool = False
    ) -> dict:
        sim = self.sim_for(run)
        async with self.lock:
            try:
                rule, ended = sim.engine.remove_rule(rule_id, end_interventions)
            except InterventionError as e:
                raise self._map(e) from e
            events = [
                {"type": "intervention_ended", "intervention": self._record_out(sim, r), "run": run}
                for r in ended
            ]
            events.extend(self._rules_changed(run, sim))
        log.info("rule_removed id=%s run=%s", rule_id, run)
        for ev in events:
            self._broadcast_event(ev)
        return rule.to_dict()

    def rules(self, run: str = "a") -> list[dict]:
        return self._rules_out(self.sim_for(run))

    @staticmethod
    def _rules_out(sim: Sim) -> list[dict]:
        return [r.to_dict() for r in sim.engine.rules]

    def _rules_changed(self, run: str, sim: Sim) -> list[dict]:
        """A "rules" event with the run's current rules if they changed since last sent."""
        if sim.engine.rules_version == sim.rules_sent:
            return []
        sim.rules_sent = sim.engine.rules_version
        return [{"type": "rules", "rules": self._rules_out(sim), "run": run}]

    def _enrich(self, sim: Sim, event: dict) -> dict:
        """Engine intervention events carry the bare record; clients get the API form."""
        if event["type"] in ("intervention_started", "intervention_ended"):
            rec = self._find(sim, event["intervention"]["id"])
            return {**event, "intervention": self._record_out(sim, rec)}
        return event

    def interventions(self, run: str = "a") -> list[dict]:
        sim = self.sim_for(run)
        return [self._record_out(sim, r) for r in sim.engine.interventions]

    def _find(self, sim: Sim, intervention_id: str) -> InterventionRecord:
        for r in sim.engine.interventions:
            if r.id == intervention_id:
                return r
        raise RunnerError("not_found", f"no intervention {intervention_id}")

    def _record_out(self, sim: Sim, rec: InterventionRecord) -> dict:
        out = rec.to_dict()
        warnings = []
        if rec.type == "contact_tracing" and not has_overlapping_testing(
            sim.engine.interventions, rec.scope
        ):
            warnings.append(
                "Contact tracing has no effect without testing & isolation in an overlapping scope."
            )
        out["warnings"] = warnings
        out["active"] = rec.ended_tick is None
        return out

    @staticmethod
    def _map(e: InterventionError) -> RunnerError:
        code = {"not_available": "conflict", "not_found": "not_found"}.get(e.code, "validation")
        if e.code == "validation" and "already ended" in e.message:
            code = "conflict"
        return RunnerError(code, e.message, e.fields)

    # ------------------------------------------------------------------ series

    def parse_scope(self, scope: str) -> tuple[str, Any]:
        if scope == "national":
            return "national", None
        if scope.startswith("state:") and scope[6:] in self.state_fips:
            return "state", scope[6:]
        if scope.startswith("county:") and scope[7:] in self.bundle.fips_to_index:
            return "county", self.bundle.fips_to_index[scope[7:]]
        raise RunnerError(
            "validation",
            f"invalid scope {scope!r}; use national, state:<fips> or county:<fips>",
            {"scope": "invalid scope"},
        )

    def _series_unlocked(self, sim: Sim, scope: str, start: int = 0) -> dict:
        kind, key = self.parse_scope(scope)
        eng = sim.engine
        if kind == "national":
            s = eng.national_series(start)
        elif kind == "state":
            s = eng.state_series(key, start)
        else:
            s = eng.county_series(key, start)
        return jsonable(s)

    async def series(self, scope: str, run: str = "a") -> dict:
        sim = self.sim_for(run)
        self.parse_scope(scope)
        async with self.lock:
            return {"scope": scope, "series": self._series_unlocked(sim, scope)}

    async def map_at(self, day: int, run: str = "a") -> bytes:
        """The county map metrics for a past day, in the frames' binary layout (metric-major
        little-endian float32)."""
        sim = self.sim_for(run)
        async with self.lock:
            tick = sim.engine.tick
            if not 0 <= day <= tick:
                raise RunnerError("validation", f"day must be 0..{tick}", {"day": "out of range"})
            return sim.engine.county_metrics_at(day).astype("<f4").tobytes()

    async def map_peaks(self, run: str = "a") -> dict:
        """Per map metric, the run's highest daily auto-range value so far: a colour range that
        holds still while replaying the map."""
        sim = self.sim_for(run)
        async with self.lock:
            peaks = sim.engine.map_peaks
            return {
                "day": sim.engine.tick,
                "peaks": {m: float(peaks[k]) for k, m in enumerate(MAP_METRICS)},
            }

    def run_metadata(self, sim: Sim) -> dict:
        return {
            "bundle_version": self.bundle.meta.get("version"),
            "scenario": sim.scenario.model_dump(mode="json"),
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "intervention_log": [r.to_dict() for r in sim.engine.interventions],
            "rules": [r.to_dict() for r in sim.engine.rules],
            "label": sim.label,
            "branched_at": sim.branched_at,
        }

    # ------------------------------------------------------------------ websocket

    async def connect(self, ws: WebSocket) -> Client:
        client = Client(ws=ws)
        self.clients.add(client)
        async with self.lock:
            self._queue_resync(client)
        client.task = asyncio.create_task(self._sender(client))
        log.info("ws_connected clients=%d", len(self.clients))
        return client

    async def disconnect(self, client: Client) -> None:
        client.closed = True
        self.clients.discard(client)
        client.wake.set()
        if client.task is not None and client.task is not asyncio.current_task():
            client.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await client.task
        log.info("ws_disconnected clients=%d", len(self.clients))

    async def select(self, client: Client, scope: str) -> None:
        self.parse_scope(scope)
        async with self.lock:
            client.scope = scope
            client.selection_points = []
            client.b_selection_points = []
            if self.sim is not None:
                msg = {
                    "type": "selection",
                    "scope": scope,
                    "series": self._series_unlocked(self.sim, scope),
                }
                if self.sim_b is not None:
                    msg["b"] = {"series": self._series_unlocked(self.sim_b, scope)}
                client.messages.append(msg)
        client.wake.set()

    def _hello(self) -> dict:
        sim = self.sim
        if sim is None:
            return {
                "type": "hello",
                "sim_id": None,
                "status": "idle",
                "day": 0,
                "speed": DEFAULT_SPEED,
            }
        st = self.status()
        return {
            "type": "hello",
            "sim_id": sim.id,
            "status": sim.status,
            "day": sim.engine.tick,
            "date": st["date"],
            "speed": sim.speed,
            "scenario": st["scenario"],
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "derived_stats": sim.info.derived_stats,
            "outbreak_over": st["outbreak_over"],
            "max_days": st["max_days"],
            "interventions": [self._record_out(sim, r) for r in sim.engine.interventions],
            "rules": self._rules_out(sim),
            "label": sim.label,
            "b": self._run_info(self.sim_b) if self.sim_b is not None else None,
        }

    def _queue_resync(self, client: Client) -> None:
        """Queue hello (+ history and a frame) for a client. Caller holds the lock."""
        client.national_points.clear()
        client.selection_points.clear()
        client.b_national_points.clear()
        client.b_selection_points.clear()
        client.events.clear()
        client.messages = [self._hello()]
        if self.sim is not None:
            try:
                self.parse_scope(client.scope)
            except RunnerError:
                client.scope = "national"
            history = {
                "type": "history",
                "national": self._series_unlocked(self.sim, "national"),
                "selection_scope": client.scope,
                "selection": self._series_unlocked(self.sim, client.scope),
            }
            if self.sim_b is not None:
                history["b"] = {
                    "national": self._series_unlocked(self.sim_b, "national"),
                    "selection": self._series_unlocked(self.sim_b, client.scope),
                }
            client.messages.append(history)
            client.frame_due = True
        client.wake.set()

    async def _resync_all(self) -> None:
        async with self.lock:
            for client in list(self.clients):
                self._queue_resync(client)

    def _publish(self, run: str, sim: Sim, result: StepResult) -> None:
        """Record one run's step output for every client. Caller holds the lock."""
        if run == "a":
            self.latest_metrics = result.county_metrics
            self.latest_states = result.states
        else:
            self.latest_metrics_b = result.county_metrics
            self.latest_states_b = result.states
        events = [{**e, "run": run} for e in result.events]
        cache: dict[str, dict] = {}
        for client in self.clients:
            scope = client.scope
            if scope not in cache:
                cache[scope] = self._point_for(sim, result, scope)
            if run == "a":
                client.national_points.append(result.national)
                client.selection_points.append(cache[scope])
            else:
                client.b_national_points.append(result.national)
                client.b_selection_points.append(cache[scope])
            client.events.extend(events)
            client.frame_due = True
            client.wake.set()

    def _point_for(self, sim: Sim, result: StepResult, scope: str) -> dict:
        kind, key = self.parse_scope(scope)
        if kind == "national":
            return result.national
        if kind == "state":
            point = result.states[key]
            if result.states_by_age is not None:
                idx = self.bundle.state_fips_list.index(key)
                point = {**point, **age_point(result.states_by_age[idx])}
            return point
        s = sim.engine.county_series(key, start=result.day)
        point = {"day": result.day, "date": result.national["date"]}
        for f in [*COUNTY_HISTORY_FIELDS, "population"]:
            point[f] = float(s[f][-1])
        return point

    def _broadcast_event(self, event: dict) -> None:
        msg = {
            "type": "event",
            **{k: v for k, v in event.items() if k != "type"},
            "event": event["type"],
        }
        for client in self.clients:
            client.messages.append(msg)
            client.wake.set()

    async def _sender(self, client: Client) -> None:
        min_interval = 1.0 / MAX_FPS
        last = 0.0
        try:
            while not client.closed:
                await client.wake.wait()
                client.wake.clear()
                messages, client.messages = client.messages, []
                for m in messages:
                    await client.ws.send_json(m)
                if client.frame_due and self.sim is not None and self.latest_metrics is not None:
                    wait = min_interval - (time.monotonic() - last)
                    if wait > 0:
                        await asyncio.sleep(wait)  # coalesce: more ticks accumulate meanwhile
                    frame, metrics = self._build_frame(client)
                    last = time.monotonic()
                    await client.ws.send_json(frame)
                    await client.ws.send_bytes(metrics)
                    if client.messages:
                        client.wake.set()
        except Exception:  # noqa: BLE001 - client went away
            client.closed = True
            self.clients.discard(client)

    def _build_frame(self, client: Client) -> tuple[dict, bytes]:
        sim = self.sim
        assert sim is not None and self.latest_metrics is not None
        frame = {
            "type": "frame",
            "day": sim.engine.tick,
            "status": sim.status,
            "ticks_per_second": sim.speed,
            "outbreak_over": bool(getattr(sim.engine, "outbreak_over", False)),
            "national_points": client.national_points,
            "selection_scope": client.scope,
            "selection_points": client.selection_points,
            "states": self.latest_states,
            "events": client.events,
            "metrics_layout": "metric-major float32 little-endian [metric][county]",
        }
        parts = [self.latest_metrics]
        b = self.sim_b
        if b is not None and self.latest_metrics_b is not None:
            # Binary payload is run "a" then run "b", each metric-major [metric][county].
            frame["runs"] = 2
            frame["b"] = {
                "outbreak_over": bool(getattr(b.engine, "outbreak_over", False)),
                "national_points": client.b_national_points,
                "selection_points": client.b_selection_points,
                "states": self.latest_states_b,
            }
            parts.append(self.latest_metrics_b)
        client.national_points, client.selection_points, client.events = [], [], []
        client.b_national_points, client.b_selection_points = [], []
        client.frame_due = False
        metrics = b"".join(np.ascontiguousarray(p, dtype="<f4").tobytes() for p in parts)
        return frame, metrics
