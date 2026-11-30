"""Benchmark engine.step() on the full bundle. Usage: uv run python tools/bench_engine.py"""

from __future__ import annotations

import time

import numpy as np

from plague.config import REPO_ROOT
from plague.data.bundle import Bundle
from plague.engine.seir_meta import SeirMetaEngine
from plague.scenario import Scenario


def main() -> None:
    bundle = Bundle.load(REPO_ROOT / "data" / "bundle")
    for deterministic in (False, True):
        sc = Scenario()
        sc.run.seed = 5
        sc.run.deterministic = deterministic
        eng = SeirMetaEngine()
        eng.initialize(sc, bundle)
        times = []
        for _ in range(365):
            t0 = time.perf_counter()
            eng.step()
            times.append(time.perf_counter() - t0)
        t = np.array(times) * 1e3
        mode = "deterministic" if deterministic else "stochastic"
        print(
            f"{mode:>13}: median {np.median(t):.2f} ms, p95 {np.percentile(t, 95):.2f} ms, "
            f"max {t.max():.2f} ms over 365 days"
        )


if __name__ == "__main__":
    main()
