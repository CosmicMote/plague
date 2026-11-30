"""Load the processed data bundle (data/bundle/) into read-only arrays."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray

AGE_GROUPS = ["0-17", "18-39", "40-64", "65-79", "80+"]


@dataclass(frozen=True)
class County:
    index: int
    fips: str
    name: str
    state_fips: str
    state_abbr: str
    centroid: tuple[float, float]
    area_km2: float


@dataclass(frozen=True)
class State:
    fips: str
    name: str
    abbr: str


@dataclass(eq=False)
class Bundle:
    """Static inputs shared by all runs. Arrays are marked read-only."""

    path: Path
    meta: dict
    counties: list[County]
    states: list[State]
    population: NDArray[np.float64]  # (C, A)
    contact: NDArray[np.float64]  # (A, A)
    commute: sp.csr_matrix  # (C, C) workers, residence row -> workplace col, off-diagonal
    airports: list[dict]
    air_od: NDArray[np.float64]  # (P, P) annual one-way passengers
    county_airport_weights: sp.csr_matrix  # (C, P)
    contact_meta: dict = field(default_factory=dict)

    @property
    def n_counties(self) -> int:
        return len(self.counties)

    @property
    def n_ages(self) -> int:
        return self.population.shape[1]

    @cached_property
    def county_pop(self) -> NDArray[np.float64]:
        return self.population.sum(axis=1)

    @cached_property
    def fips_to_index(self) -> dict[str, int]:
        return {c.fips: c.index for c in self.counties}

    @cached_property
    def state_fips_list(self) -> list[str]:
        return [s.fips for s in self.states]

    @cached_property
    def county_state_index(self) -> NDArray[np.int64]:
        """State index (into ``states``) for each county."""
        pos = {s.fips: i for i, s in enumerate(self.states)}
        return np.array([pos[c.state_fips] for c in self.counties], dtype=np.int64)

    @cached_property
    def state_membership(self) -> sp.csr_matrix:
        """(S, C) 0/1 matrix: row s selects the counties of state s."""
        c = self.n_counties
        rows = self.county_state_index
        return sp.csr_matrix((np.ones(c), (rows, np.arange(c))), shape=(len(self.states), c))

    @property
    def annual_od_trips(self) -> float:
        return float(self.meta["air"]["annual_domestic_od_trips"])

    @classmethod
    def load(cls, path: Path) -> Bundle:
        path = Path(path)
        meta = json.loads((path / "bundle.json").read_text())
        counties = [
            County(
                index=c["index"],
                fips=c["fips"],
                name=c["name"],
                state_fips=c["state_fips"],
                state_abbr=c["state_abbr"],
                centroid=(c["centroid"][0], c["centroid"][1]),
                area_km2=c["area_km2"],
            )
            for c in json.loads((path / "counties.json").read_text())
        ]
        states = [State(**s) for s in json.loads((path / "states.json").read_text())]
        contact_meta = json.loads((path / "contact_matrix.json").read_text())
        population = np.load(path / "population.npy").astype(np.float64)
        contact = np.array(contact_meta["matrix"], dtype=np.float64)
        commute = sp.load_npz(path / "commute.npz").tocsr().astype(np.float64)
        airports = json.loads((path / "airports.json").read_text())
        air_od = np.load(path / "air_od.npy").astype(np.float64)
        weights = sp.load_npz(path / "county_airport_weights.npz").tocsr().astype(np.float64)
        for arr in (population, contact, air_od):
            arr.flags.writeable = False
        return cls(
            path=path,
            meta=meta,
            counties=counties,
            states=states,
            population=population,
            contact=contact,
            commute=commute,
            airports=airports,
            air_od=air_od,
            county_airport_weights=weights,
            contact_meta=contact_meta,
        )

    def geojson_path(self, which: str) -> Path:
        if which not in ("counties", "states"):
            raise ValueError(which)
        return self.path / "geometry" / f"{which}.geojson"
