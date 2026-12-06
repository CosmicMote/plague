"""Metadata, presets and geometry (spec 8.1)."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from plague import __version__
from plague.engine.base import MAP_METRICS, POINT_FIELDS
from plague.engine.interventions import CATALOG
from plague.engine.rules import RULE_METRICS
from plague.presets import PRESETS
from plague.runner import SPEEDS
from plague.scenario import AGE_LABELS, Scenario

router = APIRouter(prefix="/api")

METRIC_INFO = {
    "active_per_100k": {"label": "Active infections", "unit": "per 100k", "fixed_max": 5000},
    "new_infections_7d_per_100k": {
        "label": "New infections (7-day)",
        "unit": "per 100k",
        "fixed_max": 5000,
    },
    "cumulative_deaths_per_100k": {
        "label": "Cumulative deaths",
        "unit": "per 100k",
        "fixed_max": 1000,
    },
    "hospitalized_per_100k": {"label": "Hospitalized", "unit": "per 100k", "fixed_max": 500},
    "immune_fraction": {"label": "Immune fraction", "unit": "fraction", "fixed_max": 1},
}


@lru_cache(maxsize=4)
def _etag(path: Path, mtime: float) -> str:
    return '"' + hashlib.sha256(path.read_bytes()).hexdigest()[:32] + '"'


def _meta_payload(request: Request) -> dict:
    bundle = request.app.state.bundle
    pop = bundle.county_pop
    spop = bundle.state_membership @ pop
    scenario_defaults = Scenario().model_dump(mode="json")
    return {
        "version": __version__,
        "bundle": bundle.meta,
        "counties": [
            {
                "index": c.index,
                "fips": c.fips,
                "name": c.name,
                "state_fips": c.state_fips,
                "state_abbr": c.state_abbr,
                "centroid": list(c.centroid),
                "population": int(pop[c.index]),
            }
            for c in bundle.counties
        ],
        "states": [
            {"fips": s.fips, "name": s.name, "abbr": s.abbr, "population": int(spop[i])}
            for i, s in enumerate(bundle.states)
        ],
        "age_groups": AGE_LABELS,
        "national_population_by_age": bundle.population.sum(axis=0).tolist(),
        "metric_names": MAP_METRICS,
        "metric_info": METRIC_INFO,
        "rule_metrics": RULE_METRICS,
        "point_fields": POINT_FIELDS,
        "limits": {"speeds": list(SPEEDS), "max_days": 3650},
        "defaults": scenario_defaults,
        "scenario_schema": Scenario.model_json_schema(),
        "intervention_catalog": {
            k: {**v, "scopes": ["national", "state"]} for k, v in CATALOG.items()
        },
        "airports": [
            {"code": a["code"], "name": a["name"], "county_index": a["county_index"]}
            for a in bundle.airports
        ],
    }


@router.get("/meta")
async def meta(request: Request) -> dict:
    if not hasattr(request.app.state, "meta_cache"):
        request.app.state.meta_cache = _meta_payload(request)
    return request.app.state.meta_cache


@router.get("/presets")
async def presets() -> dict:
    return {"presets": PRESETS, "default": "covid_like"}


@router.get("/geo/{which}.geojson")
async def geo(which: str, request: Request):
    if which not in ("counties", "states"):
        return Response(status_code=404)
    path: Path = request.app.state.bundle.geojson_path(which)
    etag = _etag(path, path.stat().st_mtime)
    headers = {"ETag": etag, "Cache-Control": "public, max-age=86400, must-revalidate"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type="application/geo+json", headers=headers)
