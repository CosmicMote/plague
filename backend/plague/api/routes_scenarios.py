"""Saved scenarios (spec 8.3)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request

from plague.api.routes_sim import parse_scenario

router = APIRouter(prefix="/api/scenarios")


@router.get("")
async def list_scenarios(request: Request) -> dict:
    return {"scenarios": request.app.state.store.list()}


@router.get("/{name}")
async def get_scenario(request: Request, name: str) -> dict:
    return request.app.state.store.get(name)


@router.put("/{name}")
async def put_scenario(request: Request, name: str, body: dict[str, Any] = Body(...)) -> dict:
    scenario = parse_scenario(body, prefix="")
    return request.app.state.store.put(name, scenario)


@router.delete("/{name}")
async def delete_scenario(request: Request, name: str) -> dict:
    request.app.state.store.delete(name)
    return {"deleted": name}
