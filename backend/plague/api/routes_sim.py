"""Simulation lifecycle, control, interventions, series and export (spec 8.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from plague import export
from plague.api.errors import ApiError
from plague.api.schemas import ControlRequest, InterventionCreate, InterventionPatch, field_errors
from plague.runner import RunnerError, SimRunner
from plague.scenario import Scenario

router = APIRouter(prefix="/api/sim")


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
    return await _runner(request).create(scenario)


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


@router.post("/control")
async def control(request: Request, body: ControlRequest) -> dict:
    return await _runner(request).control(body.action, body.ticks_per_second)


@router.get("/interventions")
async def list_interventions(request: Request) -> dict:
    return {"interventions": _runner(request).interventions()}


@router.post("/interventions", status_code=201)
async def add_intervention(request: Request, body: InterventionCreate) -> dict:
    return await _runner(request).add_intervention(
        body.type, body.scope, body.params, body.ramp_days
    )


@router.patch("/interventions/{intervention_id}")
async def modify_intervention(
    request: Request, intervention_id: str, body: InterventionPatch
) -> dict:
    return await _runner(request).modify_intervention(
        intervention_id, body.model_dump(exclude_unset=True)
    )


@router.delete("/interventions/{intervention_id}")
async def end_intervention(request: Request, intervention_id: str) -> dict:
    return await _runner(request).end_intervention(intervention_id)


@router.get("/series")
async def series(request: Request, scope: str = Query("national")) -> dict:
    return await _runner(request).series(scope)


@router.get("/export")
async def export_run(
    request: Request,
    format: str = Query("json", pattern="^(csv|json)$"),
    scope: str = Query("national", pattern="^(national|states|counties)$"),
):
    runner = _runner(request)
    sim = runner.sim
    if sim is None:
        raise RunnerError("not_found", "no simulation")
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
    slug = "".join(ch if ch.isalnum() else "-" for ch in sim.scenario.name.lower()).strip("-")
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
