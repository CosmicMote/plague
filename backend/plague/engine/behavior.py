"""Public response (spec 7.7): always on.

Perceived risk from smoothed severity signals (county, state, nation) drives a voluntary contact
reduction that erodes with fatigue; mandate compliance decays with mandate fatigue.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray

from plague.scenario import Response

FloatArray = NDArray[np.float64]
EPS = 1e-9


@dataclass
class BehaviorOutput:
    perceived_risk: FloatArray  # (C,)
    v_eff: FloatArray  # (C,) effective voluntary contact reduction
    kappa: FloatArray  # (C,) mandate compliance


class Behavior:
    def __init__(self, cfg: Response, state_membership: sp.csr_matrix, county_state: NDArray):
        self.cfg = cfg
        self.state_m = state_membership
        self.county_state = county_state
        c = state_membership.shape[1]
        s = state_membership.shape[0]
        self.alpha = 1.0 - 2.0 ** (-1.0 / cfg.risk_ema_halflife_days)
        self.ema_c = np.zeros(c)
        self.ema_s = np.zeros(s)
        self.ema_n = 0.0
        self.fatigue = np.zeros(c)
        self.mandate_fatigue = np.zeros(c)

    def update(
        self,
        hospitalized: FloatArray,
        deaths_7d_mean: FloatArray,
        living: FloatArray,
        mandate_nominal: FloatArray,
    ) -> BehaviorOutput:
        """Advance behavioural state by one tick using start-of-day quantities (all (C,))."""
        cfg = self.cfg
        w = cfg.deaths_signal_weight

        def signal(h: FloatArray | float, d: FloatArray | float, n: FloatArray | float):
            n = np.maximum(n, 1.0)
            return (np.asarray(h) + w * np.asarray(d)) / n * 1e5

        s_c = signal(hospitalized, deaths_7d_mean, living)
        s_s = signal(
            self.state_m @ hospitalized, self.state_m @ deaths_7d_mean, self.state_m @ living
        )
        s_n = float(signal(hospitalized.sum(), deaths_7d_mean.sum(), living.sum()))
        a = self.alpha
        self.ema_c += a * (s_c - self.ema_c)
        self.ema_s += a * (s_s - self.ema_s)
        self.ema_n += a * (s_n - self.ema_n)

        rw = cfg.risk_weights
        risk = (
            rw.local * self.ema_c
            + rw.state * self.ema_s[self.county_state]
            + rw.national * (self.ema_n)
        )
        vmax = cfg.voluntary_max_reduction
        v = vmax * risk / (risk + cfg.risk_half_saturation)
        self.fatigue += (v - self.fatigue) / cfg.fatigue_days
        if vmax > 0:
            v_eff = np.maximum(v * (1.0 - cfg.fatigue_strength * self.fatigue / vmax), 0.0)
        else:
            v_eff = np.zeros_like(v)

        self.mandate_fatigue += (mandate_nominal - self.mandate_fatigue) / cfg.mandate_fatigue_days
        kappa = cfg.public_trust * (
            1.0
            - cfg.mandate_fatigue_strength * self.mandate_fatigue / np.maximum(mandate_nominal, EPS)
        )
        kappa = np.clip(kappa, 0.0, 1.0)
        return BehaviorOutput(perceived_risk=risk, v_eff=v_eff, kappa=kappa)
