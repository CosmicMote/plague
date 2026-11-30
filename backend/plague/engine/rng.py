"""Seeded randomness (spec 7.10).

``SeedSequence(seed).spawn(2)``: child 0 chooses the seed county, child 1 drives all simulation
draws. The engine calls the simulation generator in a fixed order each tick; draws are made only
for array elements where both ``n > 0`` and ``p > 0`` (a pure function of the state, so runs
remain reproducible and the skip never depends on timing or UI activity).
"""

from __future__ import annotations

import secrets

import numpy as np
from numpy.typing import NDArray

MAX_SEED = 2**63


# Generated seeds use 53 bits so they survive a round trip through JavaScript numbers (the
# browser UI displays, copies and re-submits them). Explicit seeds up to 2**63 - 1 are accepted.
GENERATED_SEED_BITS = 53


def resolve_seed(seed: int | None) -> int:
    return secrets.randbits(GENERATED_SEED_BITS) if seed is None else int(seed)


def make_generators(seed: int) -> tuple[np.random.Generator, np.random.Generator]:
    ss = np.random.SeedSequence(seed)
    child_county, child_sim = ss.spawn(2)
    return np.random.default_rng(child_county), np.random.default_rng(child_sim)


class Sampler:
    """Binomial flows in stochastic mode, expected values in deterministic mode."""

    def __init__(self, rng: np.random.Generator | None):
        self.rng = rng

    @property
    def deterministic(self) -> bool:
        return self.rng is None

    def binomial(self, n: NDArray[np.float64], p: NDArray[np.float64] | float) -> NDArray:
        p_arr = np.broadcast_to(np.asarray(p, dtype=np.float64), n.shape)
        if self.rng is None:
            return n * p_arr
        out = np.zeros(n.shape, dtype=np.float64)
        mask = (n > 0) & (p_arr > 0)
        if mask.any():
            n_int = np.rint(n[mask]).astype(np.int64)
            pm = np.clip(p_arr[mask], 0.0, 1.0)
            out[mask] = self.rng.binomial(n_int, pm)
        return out
