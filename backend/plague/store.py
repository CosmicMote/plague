"""Saved scenarios: JSON files under ${PLAGUE_DATA_DIR}/scenarios/<slug>.json (spec 8.3)."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile
from pathlib import Path

from plague.scenario import Scenario

_SLUG_RE = re.compile(r"[^a-z0-9]+")
MAX_SLUG = 80


class StoreError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", name.lower()).strip("-")[:MAX_SLUG].strip("-")
    if not slug:
        raise StoreError("validation", "scenario name must contain letters or digits")
    return slug


class ScenarioStore:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir) / "scenarios"

    def _path(self, name: str) -> Path:
        path = (self.dir / f"{slugify(name)}.json").resolve()
        if path.parent != self.dir.resolve():  # defence in depth; slugs cannot traverse
            raise StoreError("validation", "invalid scenario name")
        return path

    def list(self) -> list[dict]:
        if not self.dir.exists():
            return []
        out = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                data = json.loads(p.read_text())
                display = data.get("name") or p.stem
            except (OSError, json.JSONDecodeError):
                display = p.stem
            mtime = dt.datetime.fromtimestamp(p.stat().st_mtime, dt.UTC)
            out.append(
                {
                    "name": display,
                    "slug": p.stem,
                    "updated_at": mtime.isoformat(timespec="seconds"),
                    "path": f"scenarios/{p.name}",
                }
            )
        return out

    def get(self, name: str) -> dict:
        path = self._path(name)
        if not path.exists():
            raise StoreError("not_found", f"no saved scenario {name!r}")
        return json.loads(path.read_text())

    def put(self, name: str, scenario: Scenario) -> dict:
        path = self._path(name)
        self.dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(scenario.model_dump(mode="json"), indent=2)
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
        return {"name": scenario.name, "slug": path.stem, "path": f"scenarios/{path.name}"}

    def delete(self, name: str) -> None:
        path = self._path(name)
        if not path.exists():
            raise StoreError("not_found", f"no saved scenario {name!r}")
        path.unlink()
