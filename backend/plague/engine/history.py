"""Growable per-day history buffers.

Memory estimate (docs/decisions.md #2): county history is ``days × 8 × C`` float32 =
1,826 × 8 × 3,108 × 4 B ≈ 182 MB at max_days = 1825; national + 49 state series of 17–18 float64
fields add < 15 MB; the per-age national (float64) and state (float32) buffers, 9 fields × 5 age
groups, add about 16 MB more. Buffers are allocated once for the run's full length with
``np.zeros``, whose pages are mapped lazily, so resident memory grows only as days are written
(growing by copying instead fragments the heap and roughly multiplies peak RSS). They still grow
if a caller steps past the planned length.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

CHUNK = 128


class DayBuffer:
    """Stores one array of shape ``row_shape`` per day, growing in chunks."""

    def __init__(self, row_shape: tuple[int, ...], dtype: type = np.float64, capacity: int = CHUNK):
        self.row_shape = row_shape
        self.dtype = dtype
        self._data = np.zeros((max(capacity, 1), *row_shape), dtype=dtype)
        self.length = 0

    def append(self, row: NDArray) -> None:
        if self.length == self._data.shape[0]:
            grown = np.zeros((self._data.shape[0] + CHUNK, *self.row_shape), dtype=self.dtype)
            grown[: self.length] = self._data[: self.length]
            self._data = grown
        self._data[self.length] = row
        self.length += 1

    @property
    def data(self) -> NDArray:
        return self._data[: self.length]

    def nbytes(self) -> int:
        return int(self._data.nbytes)
