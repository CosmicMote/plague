"""Contact-matrix utilities (pure NumPy; used by the bundle build and by tests).

Convention: ``c[k, l]`` is the mean number of daily contacts that a person in age band ``k`` has
with people in age band ``l``. Reciprocity at population weights ``n`` means the total number of
contacts between two bands is the same counted from either side: ``n_k c_kl == n_l c_lk``.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


def make_reciprocal(c: FloatArray, n: FloatArray) -> FloatArray:
    """Return the reciprocal matrix closest to ``c`` at population weights ``n``.

    Uses the standard symmetrization of total contacts: ``c'_kl = (n_k c_kl + n_l c_lk) / (2 n_k)``.
    """
    c = np.asarray(c, dtype=np.float64)
    n = np.asarray(n, dtype=np.float64)
    total = c * n[:, None]
    sym = 0.5 * (total + total.T)
    return sym / n[:, None]


def aggregate(c: FloatArray, membership: FloatArray) -> FloatArray:
    """Aggregate a fine-band contact matrix to coarser groups.

    ``membership[k, a]`` is the number of people of fine band ``k`` that belong to coarse group
    ``a`` (a band may be split across groups). People in a piece of band ``k`` keep band ``k``'s
    contact rates, and contacts with band ``l`` are split across groups in proportion to band
    ``l``'s population. Result: ``C = diag(1/N) Mᵀ c diag(1/n) M``. If ``c`` is reciprocal at the
    band populations ``n = M·1``, the result is reciprocal at group populations ``N = Mᵀ·1``.
    """
    m = np.asarray(membership, dtype=np.float64)
    n = m.sum(axis=1)
    big_n = m.sum(axis=0)
    share = m / n[:, None]  # fraction of band l's population in group b
    return (m.T @ c @ share) / big_n[:, None]


def reciprocity_error(c: FloatArray, n: FloatArray) -> float:
    """Max relative asymmetry of total contacts ``n_a C_ab`` vs ``n_b C_ba``."""
    total = np.asarray(c) * np.asarray(n)[:, None]
    denom = np.maximum(np.abs(total) + np.abs(total.T), 1e-300)
    return float(np.max(2 * np.abs(total - total.T) / denom))
