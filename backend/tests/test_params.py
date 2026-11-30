"""Spec test 12.1: beta calibration."""

from __future__ import annotations

import numpy as np
import pytest

from plague.engine.params import derive, ngm, spectral_radius
from plague.presets import PRESETS, preset_pathogen
from plague.scenario import Pathogen, Scenario


@pytest.mark.parametrize("preset", list(PRESETS))
def test_beta_calibration_presets(bundle, preset):
    sc = Scenario(pathogen=preset_pathogen(preset))
    pop = bundle.population.sum(axis=0)
    dp = derive(sc, bundle.contact, pop)
    k = dp.beta * ngm(bundle.contact, pop, pop, dp.duration_weight)
    assert spectral_radius(k) == pytest.approx(sc.pathogen.r0, abs=1e-9)


def test_beta_calibration_random_sets():
    rng = np.random.default_rng(7)
    for _ in range(25):
        contact = rng.uniform(0.2, 8, size=(5, 5))
        pop = rng.uniform(1e5, 5e7, size=5)
        pathogen = Pathogen(
            r0=float(rng.uniform(0.5, 20)),
            incubation_days=float(rng.uniform(1, 21)),
            exposed_relative_infectiousness=float(rng.uniform(0, 1)),
            infectious_days=float(rng.uniform(1, 30)),
            asymptomatic_fraction=rng.uniform(0, 1, 5).tolist(),
            asymptomatic_relative_infectiousness=float(rng.uniform(0, 1)),
            hospitalization_rate=rng.uniform(0, 1, 5).tolist(),
            hospital_days=float(rng.uniform(1, 60)),
            hospital_fatality=rng.uniform(0, 1, 5).tolist(),
            hospital_relative_infectiousness=float(rng.uniform(0, 1)),
        )
        dp = derive(Scenario(pathogen=pathogen), contact, pop)
        k = dp.beta * ngm(contact, pop, pop, dp.duration_weight)
        assert spectral_radius(k) == pytest.approx(pathogen.r0, abs=1e-9)


def test_daily_probability_is_inverse_duration():
    dp = derive(Scenario(), np.ones((5, 5)), np.ones(5))
    assert dp.p_sigma == pytest.approx(1 / 4)
    assert dp.p_gamma == pytest.approx(1 / 5)
    assert dp.p_eta == pytest.approx(1 / 8)
    assert dp.p_wane == 0.0
