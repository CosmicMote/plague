"""Serving under a reverse-proxy URL prefix (PLAGUE_BASE_PATH) that the proxy passes through."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from helpers import recv_until

from plague.config import REPO_ROOT, Settings, normalize_base_path
from plague.main import create_app


@pytest.mark.parametrize(
    "raw, expected",
    [("", ""), ("/", ""), ("plague", "/plague"), ("/plague/", "/plague"), ("/a//b/", "/a/b")],
)
def test_normalize_base_path(raw, expected):
    assert normalize_base_path(raw) == expected


@pytest.fixture(scope="module")
def prefixed(bundle, tmp_path_factory):
    dist = tmp_path_factory.mktemp("dist")
    (dist / "assets").mkdir()
    (dist / "assets" / "index-abc.js").write_text("console.log(1)")
    (dist / "index.html").write_text(
        '<!doctype html><html><head><script src="./assets/index-abc.js"></script></head></html>'
    )
    settings = Settings(
        host="127.0.0.1",
        port=0,
        data_dir=tmp_path_factory.mktemp("var"),
        log_level="warning",
        bundle_dir=REPO_ROOT / "data" / "bundle",
        frontend_dist=dist,
        base_path="/plague",
    )
    with TestClient(create_app(settings, bundle)) as c:
        yield c


def test_routes_under_prefix_and_without_it(prefixed):
    assert prefixed.get("/plague/api/health").json() == {"ok": True}
    # Unprefixed requests still work (the container healthcheck, direct access).
    assert prefixed.get("/api/health").json() == {"ok": True}
    assert prefixed.get("/plague/api/meta").status_code == 200
    assert prefixed.get("/plague/api/nope").status_code == 404
    r = prefixed.get("/plague?x=1", follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == "/plague/?x=1"
    # Only a whole path segment counts as the prefix: this is an unknown page (the SPA), not
    # the health endpoint.
    assert "<base" in prefixed.get("/plaguey/api/health").text


def test_index_carries_base_tag_and_assets_resolve(prefixed):
    for path in ["/plague/", "/plague/index.html", "/plague/some/deep/link"]:
        r = prefixed.get(path)
        assert r.status_code == 200 and '<head>\n    <base href="/plague/" />' in r.text, path
        assert r.headers["cache-control"] == "no-cache"
    assert prefixed.get("/plague/assets/index-abc.js").text == "console.log(1)"


def test_websocket_under_prefix(prefixed):
    with prefixed.websocket_connect("/plague/ws/sim") as ws:
        assert recv_until(ws, "hello")["status"] == "idle"
