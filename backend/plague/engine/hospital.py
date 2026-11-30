"""Hospital capacity (pooled by state) and overflow mortality (spec 7.8)."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


def state_capacity(state_pop: FloatArray, beds_per_1000: float, surge: FloatArray) -> FloatArray:
    return state_pop / 1000.0 * beds_per_1000 * (1.0 + surge)


def overflow_fraction(occupancy: FloatArray, capacity: FloatArray) -> FloatArray:
    return np.maximum(0.0, occupancy - capacity) / np.maximum(occupancy, 1.0)


def effective_fatality(
    d: FloatArray,
    overflow_by_county: FloatArray,
    overflow_multiplier: float,
    treatment_coverage: FloatArray,
    treatment_efficacy: float,
) -> FloatArray:
    """``d_eff (C, A) = clip(d_a (1 + (mult − 1) ofl) (1 − coverage · efficacy), 0, 1)``."""
    county = (1.0 + (overflow_multiplier - 1.0) * overflow_by_county) * (
        1.0 - treatment_coverage * treatment_efficacy
    )
    return np.clip(d[None, :] * county[:, None], 0.0, 1.0)
