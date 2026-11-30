from __future__ import annotations

import pytest

from plague.config import REPO_ROOT
from plague.data.bundle import Bundle


@pytest.fixture(scope="session")
def bundle() -> Bundle:
    return Bundle.load(REPO_ROOT / "data" / "bundle")
