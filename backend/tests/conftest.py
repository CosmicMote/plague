from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from plague.config import REPO_ROOT, Settings
from plague.data.bundle import Bundle
from plague.main import create_app


@pytest.fixture(scope="session")
def bundle() -> Bundle:
    return Bundle.load(REPO_ROOT / "data" / "bundle")


@pytest.fixture(scope="module")
def app(bundle, tmp_path_factory):
    settings = Settings(
        host="127.0.0.1",
        port=0,
        data_dir=tmp_path_factory.mktemp("var"),
        log_level="warning",
        bundle_dir=REPO_ROOT / "data" / "bundle",
        frontend_dist=tmp_path_factory.mktemp("nodist"),
    )
    return create_app(settings, bundle)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c
