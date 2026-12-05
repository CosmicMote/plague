"""Runtime configuration from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    log_level: str
    bundle_dir: Path
    frontend_dist: Path
    # URL prefix the app is served under behind a reverse proxy, e.g. "/plague"; "" = the root.
    base_path: str = ""


def normalize_base_path(value: str) -> str:
    """ "plague", "/plague/" and "/plague" all become "/plague"; "" and "/" become ""."""
    parts = [p for p in value.strip().split("/") if p]
    return "/" + "/".join(parts) if parts else ""


def load_settings() -> Settings:
    return Settings(
        host=os.environ.get("PLAGUE_HOST", "127.0.0.1"),
        port=int(os.environ.get("PLAGUE_PORT", "8000")),
        data_dir=Path(os.environ.get("PLAGUE_DATA_DIR", "./var")).resolve(),
        log_level=os.environ.get("PLAGUE_LOG_LEVEL", "info"),
        bundle_dir=Path(os.environ.get("PLAGUE_BUNDLE_DIR", REPO_ROOT / "data" / "bundle")),
        frontend_dist=Path(os.environ.get("PLAGUE_FRONTEND_DIST", REPO_ROOT / "frontend" / "dist")),
        base_path=normalize_base_path(os.environ.get("PLAGUE_BASE_PATH", "")),
    )
