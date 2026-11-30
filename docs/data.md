# Data pipeline

`make data` = `tools/data/fetch.py` (downloads into `data/raw/`, gitignored) followed by
`tools/data/build_bundle.py` (writes `data/bundle/`, committed). The build is offline and works
from `data/raw/` alone, so manually downloaded files can be dropped in.

Source URLs, vintages and expected SHA-256 checksums are in `tools/data/sources.toml`. The
manifest of what was actually fetched (URL, checksum, retrieval time) is copied into
`data/bundle/bundle.json` under `sources`.

## Sources (verified 2026-11-29)

| Need | File(s) | Notes |
|---|---|---|
| County boundaries | Census `cb_2020_us_county_20m.zip` | Filtered to 48 states + DC |
| State boundaries | Census `cb_2020_us_state_20m.zip` | |
| Population by age | Census `CC-EST2020-AGESEX-{ST}.csv` (one per state) | `YEAR=14` = July 1, 2020. The all-states file is refused by the Census firewall for scripted clients; the per-state files are equivalent |
| Commuting | Census ACS 2016–2020 commuting flows, Table 1 (`table1.xlsx`) | Uses Connecticut planning regions; see below |
| Connecticut crosswalk | Census `ct_cou_to_cousub_crosswalk.xlsx` + `SUB-EST2020_9.csv` | Town → old county / planning region, town populations |
| Contact matrix | Prem et al. 2021, `synthetic_contacts_2021.csv` (GitHub) | USA, setting `overall`, location `all` |
| Airports | OurAirports `airports.csv` | Volatile upstream; checksum mismatch only warns |
| Enplanements | FAA CY2019 commercial service enplanements (`.xlsx`) | **Manual download**: faa.gov refuses scripted clients. `fetch.py` prints the URL and target path |
| Air OD (optional) | BTS T-100 Domestic Market 2019 CSV | **Manual**, optional. If absent the gravity fallback is used |

`fetch.py` sends an honest, identifying User-Agent. When a site refuses it, the script reports
the URL to download in a browser and the exact path to save the file to.

## Geography vintage

All county data use 2020 county definitions (Connecticut: 8 counties). The ACS 2016–2020
commuting file reports Connecticut by its 9 new planning regions (09110–09190); the build
crosswalks them to the 8 counties using town populations: each region is split across the old
counties in proportion to the July 2020 population of its towns, and region→region flows are
split by the product of both allocations. Total workers are asserted to be preserved. Any other
FIPS mismatch aborts the build.

The build asserts: unique FIPS, every county has population > 0, identical county sets in
geometry and population, every commuting county known, group sums equal totals. It produces
**3,108 counties** (48 states + DC).

## Processing

- **Population** (`population.npy`, int32 `(C,5)`): 0–17 = total − 18+; 18–39; 40–64; 65–79; 80+.
- **Contact matrix** (`contact_matrix.json`): Prem's 16×16 matrix (rows = the individual,
  `age_contactor`; columns = their contacts) is made reciprocal at US July 2020 band
  populations (`c'_kl = (n_k c_kl + n_l c_lk)/2n_k`), then aggregated to the 5 model groups. The
  15–19 band is split at 18 using Census 15–17 / 18–19 counts; the 75+ band is split into 75–79
  (→ 65–79) and 80+, both keeping the 75+ contact rates.
- **Commuting** (`commute.npz`, CSR float32): workers from residence county (row) to workplace
  county (column), off-diagonal only. Flows to workplaces outside the continental US are dropped.
- **Airports** (`airports.json`): top 150 continental airports by CY2019 enplanements, located via
  OurAirports (FAA LID, then IATA, then `K`+code ICAO ident, then keywords — needed for renamed
  airports such as PBI→DJT); `county_index` by point-in-polygon/nearest county.
- **Air OD** (`air_od.npy`, `(P,P)` annual one-way passengers): BTS if present, else gravity
  `pax_p·pax_q/d^γ` (γ = 1), zero for pairs closer than 150 km, scaled to total enplanements.
- **County→airport weights** (`county_airport_weights.npz`, `(C,P)`): within 150 km, weight ∝
  `pax·exp(−d/50 km)`, rows normalized to 1. Counties with no airport in range use their
  nearest airport with weight `exp(−(d−150 km)/100 km)` (< 1: reduced air-travel participation).
- **Air volume**: `annual_domestic_od_trips = 0.65 × total enplanements` (illustrative factor that
  removes connecting and international passengers), recorded in `bundle.json` with the per-capita
  value.
- **Geometry**: projected to EPSG:5070 (Albers equal-area) in km, coordinates rounded to 10 m;
  simplified further only if the county GeoJSON exceeds 6 MB (it does not: ~1.2 MB).
