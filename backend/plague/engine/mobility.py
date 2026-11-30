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


class TimeAllocationMixing:
    """Time-allocation matrix ``T = diag(1 - off) + T_commute + T_air`` (spec 7.5).

    - Commuting: ``Tc_ij = workers_ij * commute_time_fraction / N_i`` (sparse).
    - Air: factored through airports, never materialised as a dense C×C matrix:
      ``T_air = diag(s) (A · ODn · B − diag(dA))`` with ``A = allocᵀ`` (C×P) and ``B = alloc``
      (P×C), where ``alloc_pi ∝ pop_i W_ip`` distributes airport p's passengers over the
      counties in its catchment, ``ODn`` is the airport OD distribution (sums to 1), and
      ``s_i = 0.5 · trips_per_day · air_trip_duration_days / N_i``. The factor 0.5 assumes a
      symmetric OD: half of the one-way trips leaving county i are residents departing, half
      are visitors returning home. ``dA`` removes the within-county part (i -> i).
    - Interventions/behaviour scale rows by origin factors (``o_comm``, ``o_air``) and air
      columns by destination factors (``d_air``); the diagonal is recomputed so rows sum to 1.
    - If baseline off-diagonal mass exceeds 0.5 for a county, its off-diagonals are scaled down
      proportionally (``clip``) so ``T_ii >= 0.5``; such counties are listed in ``clipped``.
    """

    def __init__(
        self,
        population: FloatArray,
        commute,
        county_airport_weights,
        air_od: FloatArray,
        annual_od_trips: float,
        *,
        commute_time_fraction: float,
        air_trip_duration_days: float,
        air_travel_scale: float,
    ):
        import scipy.sparse as sp

        pop = np.asarray(population, dtype=np.float64)
        self.c = len(pop)
        inv_pop = np.where(pop > 0, 1.0 / pop, 0.0)
        tc = sp.diags(inv_pop * commute_time_fraction) @ sp.csr_matrix(commute)
        self.tc = sp.csr_matrix(tc)
        self.tc_t = sp.csr_matrix(self.tc.T)
        self.rc = np.asarray(self.tc.sum(axis=1)).ravel()

        w = np.asarray(sp.csr_matrix(county_airport_weights).todense())  # (C, P)
        p = w.shape[1]
        od_total = float(air_od.sum()) if p else 0.0
        trips_per_day = annual_od_trips / 365.0 * air_travel_scale
        self.has_air = p > 0 and od_total > 0 and trips_per_day > 0
        if self.has_air:
            mass = pop[:, None] * w  # (C, P)
            col = mass.sum(axis=0)
            alloc = np.where(col > 0, mass / np.where(col > 0, col, 1.0), 0.0).T  # (P, C)
            self.a_mat = np.ascontiguousarray(alloc.T)  # (C, P)
            self.b_mat = np.ascontiguousarray(alloc)  # (P, C)
            self.odn = air_od / od_total
            self.odn_t = np.ascontiguousarray(self.odn.T)
            self.s = 0.5 * trips_per_day * air_trip_duration_days * inv_pop
            self.d_a = np.einsum("ip,pq,qi->i", self.a_mat, self.odn, self.b_mat)
            ra = self.s * (self.a_mat @ (self.odn @ self.b_mat.sum(axis=1)) - self.d_a)
        else:
            ra = np.zeros(self.c)
        self.ra = ra
        base_off = self.rc + ra
        self.clip = np.where(base_off > 0.5, 0.5 / np.maximum(base_off, 1e-300), 1.0)
        self.clipped = np.flatnonzero(base_off > 0.5)
        self.set_factors(np.ones(self.c), np.ones(self.c), np.ones(self.c))

    def baseline_diagonal(self) -> FloatArray:
        return 1.0 - self.clip * (self.rc + self.ra)

    def set_factors(self, o_comm: FloatArray, o_air: FloatArray, d_air: FloatArray) -> None:
        self.fc = self.clip * o_comm
        off = self.fc * self.rc
        if self.has_air:
            self.fa = self.clip * o_air * self.s
            self.da = np.asarray(d_air, dtype=np.float64)
            air_rows = self.a_mat @ (self.odn @ (self.b_mat @ self.da)) - self.d_a * self.da
            off = off + self.fa * air_rows
        self.diag = 1.0 - off

    def apply(self, y: FloatArray) -> FloatArray:
        """``T @ y``."""
        out = self.diag[:, None] * y + self.fc[:, None] * (self.tc @ y)
        if self.has_air:
            dy = self.da[:, None] * y
            air = self.a_mat @ (self.odn @ (self.b_mat @ dy)) - self.d_a[:, None] * dy
            out += self.fa[:, None] * air
        return out

    def apply_transpose(self, x: FloatArray) -> FloatArray:
        """``Tᵀ @ x``."""
        out = self.diag[:, None] * x + self.tc_t @ (self.fc[:, None] * x)
        if self.has_air:
            ux = self.fa[:, None] * x
            air = self.b_mat.T @ (self.odn_t @ (self.a_mat.T @ ux)) - self.d_a[:, None] * ux
            out += self.da[:, None] * air
        return out

    def dense(self) -> FloatArray:
        """Materialise T (for tests on small bundles)."""
        return self.apply(np.eye(self.c))


def mixing_from_bundle(scenario, bundle) -> TimeAllocationMixing:
    m = scenario.mobility
    return TimeAllocationMixing(
        bundle.county_pop,
        bundle.commute,
        bundle.county_airport_weights,
        bundle.air_od,
        bundle.annual_od_trips,
        commute_time_fraction=m.commute_time_fraction,
        air_trip_duration_days=m.air_trip_duration_days,
        air_travel_scale=m.air_travel_scale,
    )
