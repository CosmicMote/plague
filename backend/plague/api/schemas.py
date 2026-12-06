"""Request/response models for the REST API (JSON on the wire is snake_case)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from plague.scenario import Scenario

__all__ = [
    "BranchRequest",
    "ControlRequest",
    "EndCompareRequest",
    "InterventionCreate",
    "InterventionPatch",
    "RuleCreate",
    "Scenario",
    "field_errors",
]


class _Req(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ControlRequest(_Req):
    action: Literal["play", "pause", "step", "set_speed"]
    ticks_per_second: float | None = None


class BranchRequest(_Req):
    label: str | None = Field(None, max_length=80)


class EndCompareRequest(_Req):
    keep: Literal["a", "b"] = "a"


class InterventionCreate(_Req):
    type: str
    scope: str = "national"
    params: dict[str, Any] = {}
    ramp_days: float | None = None


class RuleCreate(_Req):
    """An automatic intervention rule (plague.engine.rules); cross-field checks happen there."""

    type: str
    scope: str = "national"  # "national" | "state:<fips>" | "each_state"
    params: dict[str, Any] = {}
    ramp_days: float | None = None
    label: str = Field("", max_length=120)
    start_day: int | None = Field(None, ge=0)
    start_metric: str | None = None
    start_above: float | None = None
    end_after_days: int | None = Field(None, ge=1, le=3650)
    end_metric: str | None = None
    end_below: float | None = None
    repeat: bool = False


class InterventionPatch(_Req):
    scope: str | None = None
    params: dict[str, Any] | None = None
    ramp_days: float | None = None


def field_errors(exc: ValidationError, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"] if p != "__root__")
        key = f"{prefix}{loc}" if loc else (prefix.rstrip(".") or "_")
        msg = err["msg"]
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, ") :]
        out[key] = msg
    return out
