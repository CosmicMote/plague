"""Uniform error responses: ``{"error": {"code", "message", "fields"?}}``."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from plague.runner import RunnerError
from plague.store import StoreError

STATUS = {"validation": 400, "not_found": 404, "conflict": 409}


def error_response(status: int, code: str, message: str, fields: dict | None = None):
    body: dict = {"error": {"code": code, "message": message}}
    if fields:
        body["error"]["fields"] = fields
    return JSONResponse(status_code=status, content=body)


class ApiError(Exception):
    def __init__(self, code: str, message: str, fields: dict | None = None):
        self.code, self.message, self.fields = code, message, fields


def install(app: FastAPI) -> None:
    @app.exception_handler(RunnerError)
    async def _runner(_req: Request, exc: RunnerError):
        return error_response(STATUS.get(exc.code, 400), exc.code, exc.message, exc.fields)

    @app.exception_handler(StoreError)
    async def _store(_req: Request, exc: StoreError):
        return error_response(STATUS.get(exc.code, 400), exc.code, exc.message)

    @app.exception_handler(ApiError)
    async def _api(_req: Request, exc: ApiError):
        return error_response(STATUS.get(exc.code, 400), exc.code, exc.message, exc.fields)

    @app.exception_handler(RequestValidationError)
    async def _schema(_req: Request, exc: RequestValidationError):
        fields = {}
        for err in exc.errors():
            loc = [str(p) for p in err["loc"] if p not in ("body",)]
            fields[".".join(loc) or "_"] = err["msg"]
        return error_response(422, "schema_error", "request does not match the schema", fields)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_req: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail))
