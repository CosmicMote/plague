"""SimRunner: owns the single active simulation, paces ticks, and fans frames out to clients.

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
    Engine,
    InterventionRecord,
    RunInfo,
    StepResult,
)
from plague.engine.interventions import InterventionError, has_overlapping_testing
from plague.engine.seir_meta import SeirMetaEngine
from plague.export import jsonable
from plague.scenario import Scenario

log = logging.getLogger("plague.runner")

SPEEDS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0)
DEFAULT_SPEED = 2.0
MAX_FPS = 30.0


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
    status: str = "paused"
    speed: float = DEFAULT_SPEED
    created_at: str = ""


@dataclass(eq=False)
class Client:
    ws: WebSocket
    scope: str = "national"
    national_points: list[dict] = field(default_factory=list)
    selection_points: list[dict] = field(default_factory=list)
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
        self.sim: Sim | None = None
        self.lock = asyncio.Lock()
        self.clients: set[Client] = set()
        self._loop_task: asyncio.Task | None = None
        self._loop_wake = asyncio.Event()
        self.latest_metrics: np.ndarray | None = None
        self.latest_states: dict[str, dict] = {}
        self.state_fips = set(bundle.state_fips_list)

    # ------------------------------------------------------------------ lifecycle

    async def create(self, scenario: Scenario) -> dict:
        await self._stop_loop()
        engine = self.engine_factory()
        try:
            info = await asyncio.to_thread(engine.initialize, scenario, self.bundle)
        except ValueError as e:
            raise RunnerError("validation", str(e)) from e
        c = self.bundle.counties[info.seed_county_index]
        seed_county = {
            "index": c.index,
            "fips": c.fips,
            "name": c.name,
            "state": c.state_abbr,
            "state_fips": c.state_fips,
        }
        async with self.lock:
            self.sim = Sim(
                id=str(uuid.uuid4()),
                scenario=scenario,
                engine=engine,
                info=info,
                seed_county=seed_county,
                created_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            )
            result = engine.current_result()
            self.latest_metrics = result.county_metrics
            self.latest_states = result.states
        log.info(
            "sim_created sim_id=%s seed=%s seed_county=%s name=%r deterministic=%s",
            self.sim.id,
            info.resolved_seed,
            c.fips,
            scenario.name,
            scenario.run.deterministic,
        )
        await self._resync_all()
        return self.create_response()

    def create_response(self) -> dict:
        sim = self._require()
        return {
            "sim_id": sim.id,
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "derived_stats": sim.info.derived_stats,
            "status": sim.status,
            "day": sim.engine.tick,
        }

    async def delete(self) -> None:
        self._require()
        await self._stop_loop()
        async with self.lock:
            sim_id = self.sim.id if self.sim else None
            self.sim = None
            self.latest_metrics = None
            self.latest_states = {}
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
        async with self.lock:
            if sim is not self.sim:
                return
            max_days = sim.scenario.run.max_days
            if sim.engine.tick >= max_days:
                sim.status = "ended"
                return
            result: StepResult = await asyncio.to_thread(sim.engine.step)
            self._publish(sim, result)
            events = list(result.events)
            if sim.engine.tick >= max_days:
                sim.status = "ended"
                events.append({"type": "max_days_reached", "day": sim.engine.tick})
                events.append({"type": "status", "status": "ended"})
            elif any(e["type"] == "outbreak_ended" for e in result.events):
                if sim.status == "running":
                    sim.status = "paused"
                    events.append({"type": "status", "status": "paused"})
        for ev in events:
            self._broadcast_event(ev)
            log.info("event type=%s day=%s", ev["type"], sim.engine.tick)

    # ------------------------------------------------------------------ interventions

    async def add_intervention(
        self, type_: str, scope: str, params: dict | None, ramp_days: float | None, replaces=None
    ) -> dict:
        sim = self._require()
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
            "intervention_started id=%s type=%s scope=%s day=%s",
            rec.id,
            type_,
            scope,
            rec.started_tick,
        )
        self._broadcast_event({"type": "intervention_started", "intervention": out})
        return out

    async def end_intervention(self, intervention_id: str) -> dict:
        sim = self._require()
        async with self.lock:
            try:
                sim.engine.end_intervention(intervention_id)
            except InterventionError as e:
                raise self._map(e) from e
            rec = self._find(sim, intervention_id)
            out = self._record_out(sim, rec)
        log.info("intervention_ended id=%s day=%s", intervention_id, rec.ended_tick)
        self._broadcast_event({"type": "intervention_ended", "intervention": out})
        return out

    async def modify_intervention(self, intervention_id: str, changes: dict) -> dict:
        sim = self._require()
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
        await self.end_intervention(intervention_id)
        return await self.add_intervention(old.type, scope, params, ramp, replaces=intervention_id)

    def interventions(self) -> list[dict]:
        sim = self._require()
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

    async def series(self, scope: str) -> dict:
        sim = self._require()
        self.parse_scope(scope)
        async with self.lock:
            return {"scope": scope, "series": self._series_unlocked(sim, scope)}

    def run_metadata(self, sim: Sim) -> dict:
        return {
            "bundle_version": self.bundle.meta.get("version"),
            "scenario": sim.scenario.model_dump(mode="json"),
            "resolved_seed": sim.info.resolved_seed,
            "seed_county": sim.seed_county,
            "intervention_log": [r.to_dict() for r in sim.engine.interventions],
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
            if self.sim is not None:
                client.messages.append(
                    {
                        "type": "selection",
                        "scope": scope,
                        "series": self._series_unlocked(self.sim, scope),
                    }
                )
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
        }

    def _queue_resync(self, client: Client) -> None:
        """Queue hello (+ history and a frame) for a client. Caller holds the lock."""
        client.national_points.clear()
        client.selection_points.clear()
        client.events.clear()
        client.messages = [self._hello()]
        if self.sim is not None:
            try:
                self.parse_scope(client.scope)
            except RunnerError:
                client.scope = "national"
            client.messages.append(
                {
                    "type": "history",
                    "national": self._series_unlocked(self.sim, "national"),
                    "selection_scope": client.scope,
                    "selection": self._series_unlocked(self.sim, client.scope),
                }
            )
            client.frame_due = True
        client.wake.set()

    async def _resync_all(self) -> None:
        async with self.lock:
            for client in list(self.clients):
                self._queue_resync(client)

    def _publish(self, sim: Sim, result: StepResult) -> None:
        """Record a step's output for every client. Caller holds the lock."""
        self.latest_metrics = result.county_metrics
        self.latest_states = result.states
        cache: dict[str, dict] = {}
        for client in self.clients:
            scope = client.scope
            if scope not in cache:
                cache[scope] = self._point_for(sim, result, scope)
            client.national_points.append(result.national)
            client.selection_points.append(cache[scope])
            client.events.extend(result.events)
            client.frame_due = True
            client.wake.set()

    def _point_for(self, sim: Sim, result: StepResult, scope: str) -> dict:
        kind, key = self.parse_scope(scope)
        if kind == "national":
            return result.national
        if kind == "state":
            return result.states[key]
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
        client.national_points, client.selection_points, client.events = [], [], []
        client.frame_due = False
        metrics = np.ascontiguousarray(self.latest_metrics, dtype="<f4").tobytes()
        return frame, metrics
