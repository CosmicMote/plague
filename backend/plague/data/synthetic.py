"""Small synthetic bundles for tests and experiments."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import scipy.sparse as sp

from plague.data.bundle import Bundle, County, State


def synthetic_bundle(
    population: np.ndarray,
    contact: np.ndarray,
    *,
    state_of: list[str] | None = None,
    centroids: np.ndarray | None = None,
    commute: sp.spmatrix | None = None,
    airports: list[dict] | None = None,
    air_od: np.ndarray | None = None,
    county_airport_weights: sp.spmatrix | None = None,
    annual_od_trips: float = 0.0,
) -> Bundle:
    pop = np.asarray(population, dtype=np.float64)
    c, a = pop.shape
    state_of = state_of or ["01"] * c
    if centroids is None:
        centroids = np.column_stack([np.arange(c) * 50.0, np.zeros(c)])
    counties = [
        County(
            index=i,
            fips=f"{state_of[i]}{i + 1:03d}",
            name=f"County {i}",
            state_fips=state_of[i],
            state_abbr=f"S{state_of[i]}",
            centroid=(float(centroids[i, 0]), float(centroids[i, 1])),
            area_km2=100.0,
        )
        for i in range(c)
    ]
    states = [State(fips=s, name=f"State {s}", abbr=f"S{s}") for s in sorted(set(state_of))]
    p = 0 if airports is None else len(airports)
    return Bundle(
        path=Path("/nonexistent"),
        meta={"version": "synthetic", "air": {"annual_domestic_od_trips": annual_od_trips}},
        counties=counties,
        states=states,
        population=pop,
        contact=np.asarray(contact, dtype=np.float64),
        commute=sp.csr_matrix(commute if commute is not None else (c, c), dtype=np.float64),
        airports=airports or [],
        air_od=np.zeros((p, p)) if air_od is None else np.asarray(air_od, dtype=np.float64),
        county_airport_weights=sp.csr_matrix(
            county_airport_weights if county_airport_weights is not None else (c, p),
            dtype=np.float64,
        ),
        contact_meta={"group_population_weights": pop.sum(axis=0).tolist()},
    )
