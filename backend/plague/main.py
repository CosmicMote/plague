"""FastAPI app factory; mounts the API, WebSocket and the built frontend."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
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

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "ws/")):
                return JSONResponse(
                    status_code=404, content={"error": {"code": "not_found", "message": path}}
                )
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            # index.html must be revalidated so new hashed asset names are picked up.
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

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
