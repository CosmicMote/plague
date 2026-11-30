"""Mixing operators: the time-allocation matrix T (spec 7.5).

``apply_transpose(X)`` computes ``T^T X`` (occupancy aggregation, spec 7.6 step 3) and
``apply(Y)`` computes ``T Y`` (force of infection, step 4). X and Y have shape (C, k).
"""

from __future__ import annotations

from typing import Protocol

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


class Mixing(Protocol):
    def set_factors(self, o_comm: FloatArray, o_air: FloatArray, d_air: FloatArray) -> None: ...

    def apply_transpose(self, x: FloatArray) -> FloatArray: ...

    def apply(self, y: FloatArray) -> FloatArray: ...


class IdentityMixing:
    """No mobility: every county mixes only with itself (T = I)."""

    def __init__(self, c: int):
        self.c = c

    def set_factors(self, o_comm: FloatArray, o_air: FloatArray, d_air: FloatArray) -> None:
        pass

    def apply_transpose(self, x: FloatArray) -> FloatArray:
        return x

    def apply(self, y: FloatArray) -> FloatArray:
        return y
