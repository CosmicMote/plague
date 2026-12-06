"""Simulation lifecycle, control, interventions, series and export (spec 8.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import ValidationError

from plague import export
from plague.api.errors import ApiError
from plague.api.schemas import (
    BranchRequest,
    ControlRequest,
    EndCompareRequest,
    InterventionCreate,
    InterventionPatch,
    RuleCreate,
    field_errors,
)
from plague.runner import RunnerError, SimRunner
from plague.scenario import Scenario

router = APIRouter(prefix="/api/sim")

# Which run a per-run request targets: "a" (the primary run) or "b" (compare mode).
RunParam = Query("a", pattern="^(a|b)$")


def _runner(request: Request) -> SimRunner:
    return request.app.state.runner


def parse_scenario(data: Any, prefix: str = "scenario.") -> Scenario:
    if not isinstance(data, dict):
        raise ApiError("validation", "scenario must be an object", {"scenario": "required"})
    try:
        return Scenario.model_validate(data)
    except ValidationError as e:
        raise ApiError("validation", "invalid scenario", field_errors(e, prefix)) from e


@router.post("")
async def create(request: Request, body: dict[str, Any] = Body(...)) -> dict:
    scenario = parse_scenario(body.get("scenario"))
    scenario_b = None
    if body.get("scenario_b") is not None:
        scenario_b = parse_scenario(body.get("scenario_b"), "scenario_b.")
    return await _runner(request).create(scenario, scenario_b)


@router.get("")
async def get_status(request: Request) -> dict:
    runner = _runner(request)
    if runner.sim is None:
        raise RunnerError("not_found", "no simulation")
    return runner.status()


@router.delete("")
async def delete(request: Request) -> dict:
    await _runner(request).delete()
    return {"status": "idle"}


@router.post("/branch")
async def branch(request: Request, body: BranchRequest) -> dict:
    """Start compare mode: run "b" becomes a copy of run "a" at the current day."""
    return await _runner(request).branch(body.label)


@router.post("/compare/end")
async def end_compare(request: Request, body: EndCompareRequest) -> dict:
    """Leave compare mode, keeping run "a" or run "b"."""
    return await _runner(request).end_compare(body.keep)


@router.post("/control")
async def control(request: Request, body: ControlRequest) -> dict:
    return await _runner(request).control(body.action, body.ticks_per_second)


@router.get("/interventions")
async def list_interventions(request: Request, run: str = RunParam) -> dict:
    return {"interventions": _runner(request).interventions(run)}


@router.post("/interventions", status_code=201)
async def add_intervention(request: Request, body: InterventionCreate, run: str = RunParam) -> dict:
    return await _runner(request).add_intervention(
        body.type, body.scope, body.params, body.ramp_days, run=run
    )


@router.patch("/interventions/{intervention_id}")
async def modify_intervention(
    request: Request, intervention_id: str, body: InterventionPatch, run: str = RunParam
) -> dict:
    return await _runner(request).modify_intervention(
        intervention_id, body.model_dump(exclude_unset=True), run
    )


@router.delete("/interventions/{intervention_id}")
async def end_intervention(request: Request, intervention_id: str, run: str = RunParam) -> dict:
    return await _runner(request).end_intervention(intervention_id, run)


@router.get("/rules")
async def list_rules(request: Request, run: str = RunParam) -> dict:
    return {"rules": _runner(request).rules(run)}


@router.post("/rules", status_code=201)
async def add_rule(request: Request, body: RuleCreate, run: str = RunParam) -> dict:
    """Add an automatic rule; it is evaluated at once and then at the end of every day."""
    return await _runner(request).add_rule(body.model_dump(), run)


@router.delete("/rules/{rule_id}")
async def remove_rule(
    request: Request, rule_id: str, run: str = RunParam, end_interventions: bool = False
) -> dict:
    """Stop a rule. The interventions it is running keep going unless end_interventions."""
    return await _runner(request).remove_rule(rule_id, run, end_interventions)


@router.get("/series")
async def series(request: Request, scope: str = Query("national"), run: str = RunParam) -> dict:
    return await _runner(request).series(scope, run)


@router.get("/map")
async def map_at(request: Request, day: int = Query(..., ge=0), run: str = RunParam) -> Response:
    """County map metrics for a past day (0..current), for replaying the map. Binary, in the same
    layout as the WebSocket frames: metric-major little-endian float32, MAP_METRICS × counties."""
    body = await _runner(request).map_at(day, run)
    # The URL names no run id, so the same URL means different data after a new run.
    return Response(
        body, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
    )


@router.get("/map/peaks")
async def map_peaks(request: Request, run: str = RunParam) -> dict:
    return await _runner(request).map_peaks(run)


@router.get("/export")
async def export_run(
    request: Request,
    format: str = Query("json", pattern="^(csv|json)$"),
    scope: str = Query("national", pattern="^(national|states|counties)$"),
    run: str = RunParam,
):
    runner = _runner(request)
    if runner.sim is None:
        raise RunnerError("not_found", "no simulation")
    sim = runner.sim_for(run)
    # Snapshot under the lock so a running sim does not change underneath the export.
    async with runner.lock:
        meta = runner.run_metadata(sim)
        if format == "csv":
            if scope == "national":
                chunks = list(export.national_csv(meta, sim.engine.national_series()))
            elif scope == "states":
                chunks = list(export.states_csv(meta, sim.engine, runner.bundle.states))
            else:
                chunks = None
        else:
            chunks = (
                None
                if scope == "counties"
                else list(
                    export.run_json(
                        meta, sim.engine, runner.bundle.states, runner.bundle.counties, scope
                    )
                )
            )
    name = sim.label if runner.sim_b is not None else sim.scenario.name
    slug = "".join(ch if ch.isalnum() else "-" for ch in name.lower()).strip("-")
    slug = "-".join(p for p in slug.split("-") if p)
    filename = f"{slug or 'run'}-{sim.info.resolved_seed}-{scope}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    media = "text/csv" if format == "csv" else "application/json"
    if chunks is not None:
        return StreamingResponse(iter(chunks), media_type=media, headers=headers)

    # County exports are large: stream them, holding the lock per chunk.
    async def stream():
        async with runner.lock:
            gen = (
                export.counties_csv(meta, sim.engine, runner.bundle.counties)
                if format == "csv"
                else export.run_json(
                    meta, sim.engine, runner.bundle.states, runner.bundle.counties, "counties"
                )
            )
            for chunk in gen:
                yield chunk

    return StreamingResponse(stream(), media_type=media, headers=headers)
