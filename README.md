# Plague — outbreak simulator

A browser-based tool for building intuition about how a pathogen spreads through the continental
United States and which public-health interventions slow it. You configure a scenario, start it,
watch it unfold on a county map and live charts, and act as a decision-maker applying
interventions mid-run.

> **Toy model with illustrative parameters; not a forecast.** Nothing here is calibrated or
> validated against real outbreaks. See [Limitations](#limitations).

- Age-structured (5 groups) SEIR-style metapopulation model: S, E, Ia, Is, H, R, D, V in each of
  3,108 counties (48 states + DC), daily steps, stochastic (seeded binomial) or deterministic.
- Mobility: daily commuting (ACS county flows) and air travel (150 airports, gravity OD model).
- Public response is always on (risk-driven voluntary distancing with fatigue; mandate
  compliance decays). Interventions at national or state scope: distancing, air travel
  restrictions, testing & isolation, contact tracing, vaccination, treatment, hospital surge.
- Reproducible: the same seed + scenario + intervention timeline reproduces a run exactly.

The full specification is in [SPEC.md](SPEC.md); choices made where it was silent are in
[docs/decisions.md](docs/decisions.md); the data pipeline is described in
[docs/data.md](docs/data.md).

## Requirements

- Linux (x86-64/arm64) or macOS (arm64)
- Python 3.12 via [uv](https://docs.astral.sh/uv/) (uv installs Python 3.12 if needed)
- Node 22+ and npm (only to build the frontend)
- Docker (optional, for the container image)

## Quick start

```sh
make setup        # uv sync + npm install
make build        # build the frontend into frontend/dist
make run          # serve API + UI on http://127.0.0.1:8000
```

The processed data bundle (`data/bundle/`) is committed, so no network access is needed to build
or run. The app makes no outbound network calls at runtime (no CDN, tiles, fonts or telemetry).

### Development

```sh
make dev          # FastAPI with reload on :8000 + Vite dev server on :5173 (proxies /api and /ws)
```

Open http://localhost:5173.

### Tests

```sh
make test         # backend pytest (engine, API, WebSocket) + frontend vitest + svelte-check
make e2e          # Playwright tests (single run and compare mode) against the production build
make bench        # engine step-time benchmark on the full bundle
make lint         # ruff
```

The smoke test uses your installed Google Chrome. On a machine without Chrome run
`cd frontend && npx playwright install chromium` and `PW_CHANNEL=chromium make e2e`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PLAGUE_HOST` | `127.0.0.1` | Bind address |
| `PLAGUE_PORT` | `8000` | Port |
| `PLAGUE_DATA_DIR` | `./var` | Saved scenarios (`scenarios/*.json`) |
| `PLAGUE_LOG_LEVEL` | `info` | Log level (lifecycle events only at info) |
| `PLAGUE_BUNDLE_DIR` | `data/bundle` | Processed data bundle |
| `PLAGUE_FRONTEND_DIST` | `frontend/dist` | Built SPA |
| `PLAGUE_BASE_PATH` | *(empty)* | URL prefix when served behind a reverse proxy, e.g. `/plague` (see below) |

**Security:** there is no authentication. The default bind is loopback. Exposing the app beyond a
trusted LAN is unsupported. All inputs are validated, scenario names are reduced to slugs, and
the client never supplies file paths.

## Deployment

### Docker

```sh
make docker                                         # docker build -f deploy/Dockerfile -t plague .
docker run -d -p 127.0.0.1:8000:8000 -v plague-data:/data plague:latest
# or
docker compose -f deploy/docker-compose.yml up -d --build
```

The image is multi-stage (Node build stage → slim Python runtime with only runtime dependencies,
the bundle and the built SPA), runs as a non-root user, stores saved scenarios in the `/data`
volume, and has a health check on `/api/health`. Inside the container the app binds `0.0.0.0`;
the compose file publishes it on the host's loopback only. Change the mapping to `"8000:8000"`
to reach it from your LAN.

### Behind a reverse proxy under a URL prefix

Set `PLAGUE_BASE_PATH` (e.g. `/plague`) and have the proxy pass the prefix through **unchanged**
(nginx: `proxy_pass http://127.0.0.1:8000;` with no trailing slash). No rebuild is needed: the
SPA is built with relative URLs and the server writes the matching `<base href>` into
`index.html`. Requests without the prefix still work, so the container health check is unaffected.
The proxy must allow the WebSocket upgrade on `<prefix>/ws/sim`:

```nginx
location /plague/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
}
```

### systemd

```sh
sudo useradd --system --home /opt/plague plague
sudo git clone <repo> /opt/plague && cd /opt/plague
sudo uv sync --no-dev && sudo make build
sudo cp deploy/plague.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now plague
```

Edit `Environment=` lines in the unit to change host, port or data directory
(`/var/lib/plague` by default, created by `StateDirectory=`).

## Refreshing the data

```sh
make data         # tools/data/fetch.py (downloads into data/raw/) + build_bundle.py
```

- One file must be downloaded by hand because faa.gov refuses scripted downloads: the FAA CY2019
  commercial-service enplanements spreadsheet. `make data` prints the URL and the exact path to
  save it to (`data/raw/faa_cy19_commercial_service_enplanements.xlsx`).
- Optionally, drop a BTS T-100 Domestic Market 2019 CSV at
  `data/raw/bts_t100_domestic_market_2019.csv` to use observed airport OD flows instead of the
  gravity model (see `tools/data/sources.toml`).
- Source URLs, vintages and checksums are in `tools/data/sources.toml`; provenance is recorded in
  `data/bundle/bundle.json`. The build fails loudly on schema or FIPS mismatches (Connecticut's
  planning regions are crosswalked to its 2020 counties). Commit the rebuilt `data/bundle/`.

## Using the app

1. **Set up a scenario** (shown at launch and via *New scenario*): pick a pathogen preset or edit
   parameters (per-age rows for asymptomatic fraction, hospitalization and fatality), population
   seeding, public response (advanced parameters collapsible), mobility, health system,
   countermeasure availability days and run settings. The derived IFR/IHR table updates live.
   Save/load scenarios on the server or as JSON files.
2. **Start**: the run opens paused at day 0; the banner shows the seed and the seed county.
3. **Transport**: Play/Pause (Space), Step (`.`), speed 0.5–50 days/s (`[` / `]`).
4. **Map**: choose a metric, linear/log colour scale, auto/fixed range. Hover for county
   details; click a county to chart it, shift-click for its state, click empty space or press
   Esc for national. The **timeline** under the map shows the map on any earlier day (drag the
   slider) or replays the run on it (*Replay*, 5–40 days/s); *Live* returns to the latest day.
   While replaying, the auto colour range is held at the run's peak so days can be compared, and
   the charts mark the day shown. The run itself keeps going (or stays paused) meanwhile.
5. **Charts**: active infections, daily flows, hospital load vs capacity, deaths and immunity,
   R_eff (approximate) and public response. Vertical markers show intervention starts/ends.
   *Breakdown: Age* (national and state scope) splits them by age group, stacked for counts or
   as per-100k rates within each group, with a table of totals by age.
6. **Interventions**: start, edit (ends the old record and starts a new one) and end
   interventions at national or state scope, paused or running. They take effect from the next
   step. Vaccination and treatment unlock on their availability days.
   **Automatic rules** start an intervention by themselves, nationally, in one state or in each
   state separately: on a given day, or when a measure (hospitalized, hospital occupancy, new
   hospitalizations, infections or deaths, active infections) rises above a threshold. They can
   end it after some days or when a measure falls below a lower threshold, and can repeat.
   Rules are checked at the end of each day; what they start takes effect from the next step,
   as if you had started it then. Ending a rule's intervention yourself stops the rule in that
   area; removing a rule also ends what it is running. A branched run keeps the rules.
7. **Export** (top right of the side panel): run JSON (scenario, seed, seed county, intervention
   log, rules, national and state series) and CSVs (national, states, counties).
8. **Compare two runs** (optional), stepped together on one clock:
   - *Branch* (top bar) copies the current run at today's date into run B, including its random
     state, so with no changes B repeats A exactly. Then start different interventions in each
     (the Interventions tab has an A/B switch and a "both runs" option).
   - Or tick *Compare two scenarios* on the setup screen, edit scenario B (it starts as a copy of
     A), and *Start comparison*. B shares A's run settings and seed.
   - The side panel shows an A-vs-B scoreboard and charts with both runs (A solid, B dashed).
     The map shows A and B side by side with linked pan/zoom/hover when there is room, otherwise
     one map with an A / B / Δ switch (Δ: blue where B is better, red where B is worse).
   - *End compare* keeps either run as a normal single run.

## Architecture

```
Browser (Svelte 5 SPA: deck.gl map, uPlot charts)
  ├─ REST       /api/...   create/configure sim, control, interventions, scenarios, export
  └─ WebSocket  /ws/sim    hello, history, coalesced frames + binary county metrics, events

FastAPI (single process, one active simulation, or two in compare mode)
  ├─ api/        routes, schemas, uniform errors, WebSocket endpoint
  ├─ runner.py   pacing (worker-thread steps, never overlapping), play/pause/step/speed,
  │              per-client frame coalescing (≤ 30 frames/s, no ticks dropped)
  ├─ engine/     pure NumPy, knows only ticks, behind the Engine protocol (engine/base.py)
  │    seir_meta.py   state (8, C, A), daily step, metrics and history
  │    params.py      p = 1/duration, beta calibration from the next-generation matrix
  │    mobility.py    time-allocation matrix: sparse commuting + factored air network
  │    behavior.py    risk signals, voluntary reduction, fatigue, mandate compliance
  │    interventions.py  catalog, validation, ramps, independent combination
  │    hospital.py    state-pooled capacity, overflow mortality, treatment
  ├─ data/bundle.py    loads data/bundle/
  ├─ store.py          saved scenarios (JSON files)
  └─ export.py         CSV/JSON exports (streamed)
```

- The engine has no knowledge of the web layer or wall-clock time; interventions are applied at
  tick boundaries and logged by tick, and RNG use depends only on the state, so runs replay
  exactly (`SeedSequence(seed)` → children for seed county and simulation draws).
- Performance on an M-series laptop: ~3–5 ms median per step stochastic, ~2 ms deterministic
  (target ≤ 20 ms). Frames are ~20 KB JSON + 62 KB binary.
- Memory: county history is 8 float32 fields per county per day (≈ 182 MB at 1,825 days),
  allocated once per run and paged in as days are written; measured peak RSS for a full
  1,825-day run is ≈ 300 MB (target < 1 GB). Compare mode keeps two runs, roughly doubling the
  history memory and the binary frame size.
- Binary county metrics are metric-major little-endian float32, `5 × 3108` values, in canonical
  county order (`counties.json`).

## Limitations

- Toy model with illustrative defaults; not calibrated or validated against real outbreaks.
- Exponential (geometric, daily) residence times give unrealistically wide timing distributions;
  the daily discretisation also slows growth slightly versus the continuous ODE (see
  docs/decisions.md).
- County-level mixing approximates individuals: no households, schools or workplaces.
- Commuting and air flows are annual/average snapshots: no seasonality, day-of-week effects,
  holidays, or road/rail long-distance travel. ACS "commuting" includes some long-distance
  flows, which act as long-range transmission. Air OD is a gravity model by default, which
  overweights hub airports.
- Hospital capacity is a single pooled per-capita number per state, no ICU distinction.
- No births, non-pathogen deaths or ageing during a run.
- Vaccination is all-or-nothing with an approximate targeting model; no boosters or variants.
- The behaviour model is a stylised reduced form, not an empirically fitted model.
- No county-level interventions, run comparison, Alaska/Hawaii/territories, or basemap (v1).
