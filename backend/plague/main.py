"""FastAPI app factory; mounts the API, WebSocket and the built frontend."""

from __future__ import annotations

import html
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from plague.api import errors, routes_meta, routes_scenarios, routes_sim, ws
from plague.config import Settings, load_settings
from plague.data.bundle import Bundle
from plague.runner import SimRunner
from plague.store import ScenarioStore

log = logging.getLogger("plague")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


class BasePathMiddleware:
    """Serves the app under a URL prefix that a reverse proxy passes through unchanged.

    For a request under ``prefix`` (e.g. /plague/api/meta) the prefix is recorded as the ASGI
    ``root_path``, which Starlette's routing strips before matching, so routes stay defined at
    "/". Requests without the prefix (the container healthcheck, direct access) are untouched.
    The bare prefix redirects to ``prefix/`` so the page's relative URLs resolve under it.
    """

    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope["path"]
            if path == self.prefix and scope["type"] == "http":
                query = scope.get("query_string", b"").decode("latin-1")
                target = f"{self.prefix}/" + (f"?{query}" if query else "")
                await RedirectResponse(target, status_code=308)(scope, receive, send)
                return
            if path.startswith(self.prefix + "/"):
                scope = {**scope, "root_path": scope.get("root_path", "") + self.prefix}
        await self.app(scope, receive, send)


def create_app(settings: Settings | None = None, bundle: Bundle | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    bundle = bundle or Bundle.load(settings.bundle_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.runner = SimRunner(bundle)
        log.info(
            "startup counties=%d bundle_version=%s data_dir=%s",
            bundle.n_counties,
            bundle.meta.get("version"),
            settings.data_dir,
        )
        yield
        await app.state.runner.shutdown()

    app = FastAPI(title="Plague outbreak simulator", version="0.1.0", lifespan=lifespan)
    if settings.base_path:
        app.add_middleware(BasePathMiddleware, prefix=settings.base_path)
    app.state.settings = settings
    app.state.bundle = bundle
    app.state.store = ScenarioStore(settings.data_dir)
    errors.install(app)
    app.include_router(routes_meta.router)
    app.include_router(routes_sim.router)
    app.include_router(routes_scenarios.router)
    app.include_router(ws.router)

    @app.get("/api/health")
    async def health() -> dict:
        return {"ok": True}

    dist = Path(settings.frontend_dist)
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
        # The SPA is built with relative URLs; this <base> resolves them (and the client's API and
        # WebSocket URLs, see frontend/src/lib/api.ts) under the base path.
        base_tag = f'<base href="{html.escape(settings.base_path)}/" />'
        index_html = (
            (dist / "index.html")
            .read_text(encoding="utf-8")
            .replace("<head>", f"<head>\n    {base_tag}", 1)
        )

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "ws/")):
                return JSONResponse(
                    status_code=404, content={"error": {"code": "not_found", "message": path}}
                )
            candidate = (dist / path).resolve()
            if (
                path
                and candidate.name != "index.html"
                and candidate.is_file()
                and dist.resolve() in candidate.parents
            ):
                return FileResponse(candidate)
            # index.html must be revalidated so new hashed asset names are picked up.
            return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

    return app


def main() -> None:
    import uvicorn

    settings = load_settings()
    uvicorn.run(
        "plague.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        ws_max_size=1 << 20,
    )


if __name__ == "__main__":
    main()
