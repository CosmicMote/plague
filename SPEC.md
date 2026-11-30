# Plague — Outbreak Simulator: Project Specification (v1)

Spec date: 2026-11-29. Audience: Claude Code (implementer) and the project owner (Jeff).

---

## 0. How to use this document

- This is the source of truth for the v1 build. Section 2 lists decisions that are already made; do not reopen them. Where the spec is silent, choose the simplest option that fits the architecture and record the choice in `docs/decisions.md`.
- Sections marked **MUST** are required for v1. **SHOULD** items are wanted but may slip. **LATER** items are explicitly out of scope for v1, but the design must not block them.
- Numeric defaults in this spec (disease parameters, behavior parameters, capacities) are **illustrative assumptions for a toy model**, not calibrated estimates. Keep them in one config location so they are easy to tune, and label them as illustrative in the UI.
- Build in the phases in Section 13. Each phase ends with passing tests (Section 12).
- URLs for data sources in Section 6 were written from memory and **must be verified** by the implementer. Record the verified URL, retrieval date, and checksum in the bundle metadata.

---

## 1. Purpose, audience, non-goals

**Purpose.** A browser-based tool for building intuition about how a pathogen spreads through the continental United States and which public-health interventions slow it. The user configures a scenario (pathogen properties, population response, countermeasure timelines), starts it, and watches it unfold on a county-level map and live charts, while acting as a decision-maker who can apply interventions mid-run.

**Audience.** A single user (the owner), running the app on a home Linux server and viewing it in a browser on the LAN.

**Non-goals (v1).**
- Not a forecasting tool and not epidemiologically calibrated. The UI must say so.
- No individual-level (agent-based) modeling. That is the planned v2 engine; v1 must keep the engine swappable (Section 7.12).
- No multi-user support, accounts, or authentication.
- No county-level interventions (state and national only).
- No side-by-side run comparison (but runs must be replayable from a scenario + seed + intervention log, to enable comparison later).
- No Alaska, Hawaii, Puerto Rico, or other territories.
- No pathogen-engineering features of any kind. The simulator treats a pathogen as a small set of epidemiological parameters (Section 7.3) and nothing more.

---

## 2. Decisions already made

| Topic | Decision |
|---|---|
| Model type (v1) | Age-structured SEIR-style metapopulation model, one node per county, daily timestep |
| Geography | Continental US (48 states + DC), county or county-equivalent resolution (~3,100 nodes) |
| Age groups | 5 groups: 0–17, 18–39, 40–64, 65–79, 80+ |
| Compartments | S, E, Ia (asymptomatic infectious), Is (symptomatic infectious), H (hospitalized), R, D, V |
| Mobility | Short-range commuting **and** long-range air travel, both modeled |
| Stochasticity | Stochastic by default (binomial transitions) with seeded RNG; optional deterministic (expected-value) mode |
| Seed | User may supply an integer seed; otherwise the app generates one and displays it. Same seed + same scenario + same intervention log (by day) must reproduce results exactly |
| Initial outbreak location | Random county, chosen using the seed (population-weighted by default) |
| Parameters the world fixes | Pathogen, population, contact structure, countermeasure availability dates: fixed at scenario start, not editable mid-run |
| Parameters decision-makers control | Interventions: can be started, changed, and ended mid-run, at national or state scope |
| Time control | Pause, play, single-step, and adjustable speed |
| Public response | Always on (not a toggle): people reduce contacts on their own as perceived risk rises, with fatigue; mandate compliance also decays |
| Backend | Python 3.12, FastAPI, NumPy/SciPy, Pydantic v2 |
| Frontend | Svelte 5 + TypeScript + Vite (plain SPA, no SvelteKit); deck.gl for the map; uPlot for charts |
| Deployment | Single process on a local Linux server (Docker image and/or systemd); FastAPI serves the built frontend |
| Data | A script downloads and processes all source data; a processed static bundle is committed and used at build time |
| Saving | Scenarios can be saved/loaded (server-side JSON files plus browser import/export); run results can be exported to CSV and JSON |

---

## 3. Glossary and conventions

- **Tick**: one simulated day. Day 0 is the initial state; `step()` advances day *t* to *t+1*.
- **County**: a county or county-equivalent (Virginia independent cities, DC) in the bundle. Index `i` in `[0, C)`.
- **Age group**: index `a` in `[0, 5)`.
- **Scope**: the geographic extent of an intervention: `national` or `state:<2-digit state FIPS>`.
- **FIPS**: 5-digit county code (string, zero-padded) or 2-digit state code.
- All per-county/age arrays have shape `(C, A)` and dtype `float64`. In stochastic mode flows are integer-valued but stored as floats.
- Rates are per day. Daily probability from rate `r` is `p = 1 − exp(−r)`.
- Python naming: snake_case. TypeScript naming: camelCase in code, but JSON on the wire is snake_case; convert at the API boundary in one place.

---

## 4. System architecture

```
Browser (Svelte SPA)
  ├─ REST  : create/configure sim, control, interventions, scenarios, export
  └─ WebSocket : server → client stream of frames (per-tick results)

FastAPI process (single process, single active simulation in memory)
  ├─ API layer (routes, schemas, WS manager)
  ├─ Sim runner (asyncio task; paces ticks; runs engine.step() in a worker thread)
  ├─ Engine (pure Python/NumPy; no web imports)  ← swappable behind an interface
  ├─ Data bundle loader (read-only arrays + geometry)
  └─ Scenario store (JSON files on disk)
```

Key rules:

1. **The engine has no knowledge of FastAPI, WebSockets, wall-clock time, or speed.** It only knows ticks. This is what makes runs reproducible and keeps the engine swappable.
2. **One simulation at a time.** Creating a new sim replaces the old one. A reconnecting WebSocket client gets the full history so far and resumes.
3. **Interventions are queued and applied at tick boundaries.** The tick at which an intervention takes effect is recorded in the intervention log. RNG consumption depends only on tick count, never on timing or UI activity.
4. **No external network at runtime.** No CDN, no map tile server, no web fonts, no telemetry. The map has no basemap in v1 (county polygons on a plain background).

---

## 5. Repository layout and tooling

```
plague/
  SPEC.md
  README.md
  Makefile
  pyproject.toml              # uv-managed; Python 3.12
  docs/decisions.md           # implementer's log of choices where spec was silent
  backend/
    plague/
      __init__.py
      main.py                 # FastAPI app factory; mounts API + static frontend
      config.py               # env vars, paths
      api/
        routes_sim.py
        routes_scenarios.py
        routes_meta.py
        ws.py
        schemas.py            # Pydantic models (scenario, intervention, frames)
      runner.py               # SimRunner: pacing, play/pause/step/speed, history, selection
      engine/
        base.py               # Engine protocol (Section 7.12)
        seir_meta.py          # v1 engine
        params.py             # derived params, beta calibration, NGM
        mobility.py           # time-allocation matrices (commute + air)
        behavior.py           # public-response model
        interventions.py      # intervention models + combination rules
        hospital.py
        rng.py
      data/
        bundle.py             # loads data/bundle/* into a Bundle object
      presets.py              # pathogen presets (Appendix B)
    tests/
  tools/
    data/
      sources.toml            # verified source URLs, vintages, expected checksums
      fetch.py                # downloads raw data into data/raw/
      build_bundle.py         # raw → data/bundle/
  data/
    raw/                      # gitignored
    bundle/                   # committed (static, processed)
  frontend/
    package.json
    vite.config.ts
    src/
      lib/api.ts              # REST + WS client, snake_case↔camelCase boundary
      lib/stores/             # sim state, selection, ui state
      components/
        TransportBar.svelte
        ScenarioForm.svelte
        InterventionPanel.svelte
        MapView.svelte
        MapLegend.svelte
        Charts/…
      App.svelte
  deploy/
    Dockerfile
    docker-compose.yml
    plague.service            # systemd example
  var/                        # runtime data (gitignored): saved scenarios, exports
```

**Tooling.** `uv` for Python deps; `ruff` for lint/format; `pytest`; `mypy` or `pyright` (SHOULD). Node 22+, `pnpm` or `npm`, `vitest`, Playwright for one smoke test (SHOULD).

**Makefile targets (MUST):** `make data` (fetch + build bundle), `make dev` (backend with reload + Vite dev server with proxy), `make build` (frontend build → `frontend/dist`), `make test`, `make run` (production mode), `make docker`.

**Python dependencies:** fastapi, uvicorn[standard], pydantic>=2, numpy, scipy. Data-prep-only extras (dependency group): pandas, geopandas, pyogrio, shapely, pyproj, openpyxl, requests. The runtime image must not require the data-prep extras.

---

## 6. Data pipeline

### 6.1 Goals

`make data` downloads everything and produces a compact static bundle in `data/bundle/`. The bundle is committed so the app builds and runs with no network. The pipeline must be re-runnable to refresh data, record provenance, and fail loudly on schema or FIPS mismatches.

### 6.2 Sources (verify every URL before relying on it)

| Need | Preferred source | Notes |
|---|---|---|
| County boundaries | Census cartographic boundary files, `cb_2020_us_county_20m` (GENZ2020 shapefile) | 20m resolution is plenty; simplify further if the GeoJSON exceeds ~6 MB |
| State boundaries | Census `cb_2020_us_state_20m` | For the state outline overlay and state names/abbreviations |
| County population by age | Census county population estimates by age group (Vintage 2020: `cc-est2020-agesex-all.csv`, directory `programs-surveys/popest/datasets/2010-2020/counties/asrh/`) | Aggregate the 5-year age bands into the 5 model groups. Use the most recent July 2020 estimate column |
| Commuting flows | Census ACS 2016–2020 county-to-county commuting flows (`commuting-flows` tables; workers by residence county and workplace county) | Excel format; needs `openpyxl` |
| Age-mixing contact matrix | Prem et al. (2021) synthetic contact matrices for the United States (all-locations; published with the repository `kieshaprem/synthetic-contact-matrices` and the paper's supplementary data) | 16 five-year age groups; aggregate to 5 groups |
| Airports (location) | OurAirports `airports.csv` | Commercial-service airports in the continental US |
| Air travel volumes | Preferred: BTS origin–destination passenger data (DB1B market sample or T-100 domestic market). Fallback: FAA CY passenger enplanements per airport + gravity model | See 6.4 |

**FIPS vintage consistency (important).** Census changed Connecticut from 8 counties to 9 planning regions in newer data vintages. All sources must use the **same geography vintage**. This spec standardizes on 2020 county definitions (Connecticut with 8 counties), which is why Vintage 2020 population and 2020 boundaries are specified. If any source uses different geography for any county, the build script must crosswalk or abort; it must never silently drop or misalign counties. After the build, assert: no duplicate FIPS, every county has population > 0, every county present in geometry, population arrays, and mobility matrices. The expected county count (48 states + DC, 2020 definitions) is about 3,108; assert the exact number the build produces and record it.

### 6.3 Bundle contents (`data/bundle/`)

| File | Format | Contents |
|---|---|---|
| `bundle.json` | JSON | Version, build timestamp, per-source URL/vintage/checksum, county count, air-travel method used (`od_survey` or `gravity_fallback`), notes |
| `counties.json` | JSON | Array of `{index, fips, name, state_fips, state_abbr, centroid:[x,y], area_km2}`; array order = canonical county index used everywhere |
| `states.json` | JSON | Array of `{fips, name, abbr}` |
| `population.npy` | NumPy int32, shape `(C, 5)` | Population by county and model age group |
| `contact_matrix.json` | JSON | 5×5 matrix `C_ab` (mean daily contacts of an age-a person with age-b people), after aggregation, plus the age-group labels and the weights used |
| `commute.npz` | SciPy sparse CSR, shape `(C, C)`, float32 | Worker flows from residence county (row) to workplace county (column), off-diagonal only |
| `airports.json` | JSON | Selected airports `{code, name, lat, lon, county_index, annual_pax}` |
| `air_od.npy` | NumPy float32, shape `(P, P)` | Annual one-way passenger flows between airports (zero diagonal) |
| `county_airport_weights.npz` | SciPy sparse CSR, shape `(C, P)` | Row-stochastic (or zero for counties with no catchment): each county's share of air travel allocated to each airport |
| `geometry/counties.geojson` | GeoJSON | Simplified county polygons in **Albers equal-area (EPSG:5070)** coordinates in kilometers, `id` = FIPS |
| `geometry/states.geojson` | GeoJSON | Simplified state outlines in the same projection |

Projection note: geometry is pre-projected so the frontend can render with an orthographic (non-geographic) view and get the familiar Albers look without a projection library.

### 6.4 Air travel construction

1. Select commercial-service airports in the continental US that account for the large majority of passengers (default: top ~150 by enplanements; make the cutoff a setting in `sources.toml`).
2. **Airport OD matrix.** If an origin–destination dataset can be downloaded, aggregate to airport-pair annual one-way passengers, restricted to the selected airports (re-normalize if needed). If not, build a gravity matrix: `flow(p→q) ∝ pax_p · pax_q / dist(p,q)^γ`, scaled so total flow equals total enplanements. Record which method was used in `bundle.json`.
3. **County → airport weights.** Each county allocates its air travel across airports within a catchment radius (default 150 km) with weight ∝ `annual_pax · exp(−distance/50 km)`; counties with no airport in the radius use the single nearest airport with its weight tapered by distance (document the rule). Rows are normalized.
4. **Scaling.** Total domestic air passenger volume per capita is a build-time input recorded in the bundle; the runtime parameter `air_travel_scale` (Section 7.3) multiplies it.

### 6.5 Fetch behavior

`fetch.py` caches raw downloads in `data/raw/` with checksums, skips unchanged files, and prints clear errors with the manual-download URL if a site blocks scripted access (BTS is the likeliest). The build must work from `data/raw/` alone, so the owner can drop in manually downloaded files.

---

## 7. Simulation model (v1 engine)

### 7.1 Dimensions

`C` ≈ 3,100 counties × `A = 5` age groups × 8 compartments. All state fits in a few MB; one tick should take well under 20 ms (Section 11).

### 7.2 Compartments

| Code | Meaning | Infectious to community? |
|---|---|---|
| S | Susceptible | – |
| E | Exposed (infected, incubating); optional partial infectiousness `ε_E` | Weight `ε_E` (default 0) |
| Ia | Asymptomatic infectious | Weight `ρ_a` (default 0.5) |
| Is | Symptomatic infectious | Weight 1 (reduced by isolation) |
| H | Hospitalized | Weight `ε_H` (default 0) |
| R | Recovered (immune; may wane) | – |
| D | Dead | – |
| V | Vaccinated and protected (may wane) | – |

Living, community-resident population for mixing purposes: `N = S + E + Ia + Is + R + V` (excludes H and D).

Residence times are exponentially distributed (memoryless) in v1. The state layout and flow code should make it feasible to add Erlang sub-stages later (Section 14).

### 7.3 Scenario parameters (fixed for a run)

All validated by Pydantic with the ranges shown; invalid values produce field-level errors.

**Pathogen**

| Field | Type / range | Default | Meaning |
|---|---|---|---|
| `r0` | float, 0.5–20 | 2.5 | Basic reproduction number in a fully susceptible, unrestricted population (calibrates `β`) |
| `incubation_days` | float, 1–21 | 4 | Mean exposure-to-infectious/symptom-onset time (E residence) |
| `exposed_relative_infectiousness` | float, 0–1 | 0 | `ε_E`: infectiousness of E relative to Is (models presymptomatic spread cheaply) |
| `infectious_days` | float, 1–30 | 5 | Mean time in Ia or Is |
| `asymptomatic_fraction` | float[5], 0–1 | per preset | Fraction of infections that are asymptomatic, by age |
| `asymptomatic_relative_infectiousness` | float, 0–1 | 0.5 | `ρ_a` |
| `hospitalization_rate` | float[5], 0–1 | per preset | P(hospitalized \| symptomatic case ending infectious stage), by age |
| `hospital_days` | float, 1–60 | 8 | Mean hospital stay |
| `hospital_fatality` | float[5], 0–1 | per preset | P(death \| hospitalized), by age |
| `hospital_relative_infectiousness` | float, 0–1 | 0 | `ε_H` |
| `immunity_duration_days` | float or null | null | Mean duration of natural immunity; null = permanent |
| `vaccine_immunity_days` | float or null | null | Mean duration of vaccine protection; null = permanent |

**Population and seeding**

| Field | Type / range | Default | Meaning |
|---|---|---|---|
| `initial_immune_fraction` | float, 0–0.95 | 0 | Uniform fraction of every county/age group starting in R |
| `initial_infected` | int, 1–10000 | 10 | People placed in E at day 0, distributed across age groups proportionally to the seed county's age structure |
| `seed_county_mode` | enum | `random_population_weighted` | `random_population_weighted`, `random_uniform`, or `fips` |
| `seed_county_fips` | string or null | null | Required when mode is `fips` (UI for this is SHOULD; file support is MUST) |

**Population response (always on)**

| Field | Default | Meaning |
|---|---|---|
| `public_trust` | 0.7 | 0–1. Scales mandate compliance and vaccine uptake (Sections 7.7, 7.9) |
| `voluntary_max_reduction` | 0.45 | Maximum voluntary contact reduction at very high perceived risk |
| `risk_half_saturation` | 25 | Perceived-risk signal value (Section 7.7) at which voluntary reduction is half of its maximum |
| `risk_ema_halflife_days` | 5 | Smoothing of the risk signal |
| `risk_weights` | local 0.4, state 0.4, national 0.2 | How much each geographic level contributes to perceived risk (must sum to 1) |
| `deaths_signal_weight` | 10 | Weight of recent deaths relative to hospital census in the risk signal |
| `voluntary_mobility_factor` | 0.5 | Fraction of voluntary contact reduction that also reduces commuting and air travel |
| `fatigue_days` | 60 | Time constant for behavioral fatigue |
| `fatigue_strength` | 0.5 | Maximum fractional erosion of voluntary reduction from fatigue |
| `mandate_fatigue_days` | 45 | Time constant for mandate fatigue |
| `mandate_fatigue_strength` | 0.5 | Maximum fractional erosion of mandate compliance from fatigue |

**Mobility**

| Field | Default | Meaning |
|---|---|---|
| `commute_time_fraction` | 0.30 | Fraction of a commuter's contact time spent in the workplace county |
| `air_trip_duration_days` | 4 | Mean time an air traveler spends at the destination |
| `air_travel_scale` | 1.0 | Global multiplier on baseline air-travel volume |

**Health system and countermeasures**

| Field | Default | Meaning |
|---|---|---|
| `hospital_beds_available_per_1000` | 1.0 | Beds available to this pathogen per 1,000 residents (pooled by state) |
| `overflow_mortality_multiplier` | 2.0 | Fatality multiplier applied to the overflow share of hospitalized patients |
| `vaccine_available_day` | null | Day vaccination can begin; null = never |
| `vaccine_efficacy` | 0.9 | All-or-nothing: fraction of doses landing in susceptibles that confer protection |
| `vaccine_uptake_cap` | 0.95 | Maximum fraction of each group that can be dosed, multiplied by `public_trust` |
| `treatment_available_day` | null | Day an effective treatment can be deployed; null = never |
| `treatment_efficacy` | 0.5 | Fractional reduction in hospital fatality for treated patients |

**Run settings**

| Field | Default | Meaning |
|---|---|---|
| `seed` | null | Integer, 0 ≤ seed < 2^63; null = app generates and reports one |
| `start_date` | today (UTC date) | Display only; day *t* shows as `start_date + t` |
| `max_days` | 1825 | Hard stop |
| `deterministic` | false | Expected-value mode (no RNG draws) |

Scenarios also carry `schema_version` and a free-text `name` and `notes`.

### 7.4 Derived quantities and calibration

Let `σ = 1/incubation_days`, `γ = 1/infectious_days`, `η = 1/hospital_days`. Daily probabilities: `p_σ = 1 − e^{−σ}`, etc.

**Infectiousness-weighted duration per infection, by age b:**

```
D_b = ε_E/σ
    + [ (1 − pa_b) + pa_b · ρ_a ] / γ
    + ε_H · (1 − pa_b) · h_b · (1/η)
```

where `pa_b` = asymptomatic fraction, `h_b` = hospitalization rate.

**Calibrating `β`.** With national age populations `N_a`, contact matrix `C_ab`, and a fully susceptible population, the next-generation matrix with `β = 1` is

```
K̃_ab = C_ab · (N_a / N_b) · D_b
```

and `β = r0 / spectral_radius(K̃)`. Unit-test that the spectral radius of `β·K̃` equals `r0` to 1e-9.

**Effective reproduction number `R_eff(t)`** (reported in the UI, national, approximate): the spectral radius of the same matrix using current national susceptible counts `S_a(t)` in place of `N_a`, the population-weighted mean contact multiplier, and `D_b` adjusted for current isolation/tracing effects. Label it "approximate".

**Derived display stats** (shown in the scenario form, computed live from inputs): population-weighted overall infection fatality rate, `IFR_a = (1 − pa_a) · h_a · d_a` by age, overall infection hospitalization rate, and mean generation time `1/σ + 1/γ` (approximate).

### 7.5 Mixing: the time-allocation matrix

Each county's residents divide their contact time among counties. Let `T` be a `C×C` nonnegative matrix whose row `i` gives the fraction of residents of `i`'s contact time spent in county `j`. Rows sum to 1.

```
T_ij (commute, i≠j) = commute_workers_ij · commute_time_fraction / N_i^pop
T_ij (air,     i≠j) = air_trips_per_day_ij · air_trip_duration_days / N_i^pop
T_ii               = 1 − Σ_{j≠i} T_ij
```

- `commute_workers_ij` comes from `commute.npz`. `N_i^pop` is total county population from the bundle.
- `air_trips_per_day_ij` is derived from the airport network: `trips(i→j) = air_travel_scale · (annual_pax_total/365) · share_i · Σ_{p,q} W_ip · OD_pq_norm · W'_qj`, where `W` are county→airport weights, `OD_pq_norm` is the normalized airport OD distribution, and `W'_qj` distributes arrivals at airport `q` across counties in its catchment (weights proportional to destination county population × catchment weight). Implement as three factored sparse/dense products (`P`, `Q`, `R`) applied to vectors rather than materializing a dense `C×C` air matrix; or materialize it if memory (C² float32 ≈ 38 MB) is acceptable. Either way the result must satisfy the row-sum rule above.
- Check at load time that `T_ii > 0.5` for every county (flag outliers; clip off-diagonals proportionally if violated).
- Commute and air parts are kept as **separate** matrices so interventions can scale them independently.

**Scaling by interventions and behavior.** At each tick, off-diagonal mass is scaled: `T_commute(t) = D(g_i) · T_commute^off · …` with per-county origin factors for mobility (Section 7.9), air factors for origin and destination state restrictions, then diagonals are recomputed so rows still sum to 1.

### 7.6 Daily step algorithm (per tick)

All flows are computed from the **start-of-day state** and applied together at the end, so no individual moves through two compartments in one day.

1. **Resolve control state for this tick** (Section 7.9): per-county contact multiplier `m_c,i`, commute mobility multiplier, air multipliers, symptomatic isolation fraction `θ_s,i`, tracing reduction `θ_a,i`, hospital capacity, treatment coverage, vaccine allocation. Update behavior state (Section 7.7).
2. **Infectious weight** per county and age:
   `W_{i,b} = ε_E·E + ρ_a·(1 − θ_a,i)·Ia + (1 − θ_s,i)·Is + ε_H·H`.
3. **Exposure aggregation** through mixing:
   - effective occupancy `Neff_{j,b} = Σ_i T_ij(t) · N_{i,b}`
   - effective infectious `Ieff_{j,b} = Σ_i T_ij(t) · W_{i,b}`
   - prevalence `π_{j,b} = Ieff_{j,b} / Neff_{j,b}` (0 if `Neff` is 0)
4. **Force of infection** for residents of county `i`, age `a`:
   `λ_{i,a} = β · m_c,i · Σ_j T_ij(t) · Σ_b C_ab · π_{j,b}`.
   Daily infection probability `p_inf = 1 − exp(−λ)`.
5. **Transition draws** (stochastic mode; use expected values instead in deterministic mode), in this fixed order for RNG reproducibility:
   1. `E_out ~ Bin(E, p_σ)`; `to_Ia ~ Bin(E_out, pa_a)`; `to_Is = E_out − to_Ia`.
   2. `Ia_out ~ Bin(Ia, p_γ)` → R.
   3. `Is_out ~ Bin(Is, p_γ)`; `to_H ~ Bin(Is_out, h_a)`; remainder → R.
   4. `H_out ~ Bin(H, p_η)`; `to_D ~ Bin(H_out, d_eff_{i,a})`; remainder → R. (`d_eff` from Section 7.8.)
   5. Waning: `R→S ~ Bin(R, p_w)` and `V→S ~ Bin(V, p_wv)` if the corresponding durations are set.
   6. New infections: `new_E ~ Bin(S, p_inf)`.
   7. Vaccination (if active): doses `D_{i,a}` allocated this tick (Section 7.9) are distributed across the unknown-status pool `P = S + E + Ia + R`; doses landing in S: `d_S ~ Bin(D, S/P)`; successes `~ Bin(min(d_S, S − new_E), vaccine_efficacy)` move S→V. (Documented approximation: failed doses are not re-targeted; cumulative doses are capped by the uptake cap, which bounds repeats.)
6. **Apply all flows**, update counters (cumulative infections, deaths, hospitalizations, doses), record per-tick metrics.
7. **Invariant check** (debug builds and tests): no negative compartments; `Σ compartments` per county/age is constant (no births/deaths other than D accounting; migration is modeled as time-allocation, not movement of people).

### 7.7 Public response (always on)

Per tick, for each county:

1. **Severity signal** at each geographic level `x` (county, state, nation):
   `s_x = H_x/pop_x·1e5 + deaths_signal_weight · (mean daily new deaths over the last 7 days)/pop_x·1e5`.
   Smooth each with an exponential moving average with half-life `risk_ema_halflife_days`.
2. **Perceived risk**: `r_i = w_loc·s_county(i) + w_state·s_state(i) + w_nat·s_nat` using `risk_weights`.
3. **Raw voluntary reduction**: `v_i = voluntary_max_reduction · r_i / (r_i + risk_half_saturation)`.
4. **Fatigue**: maintain `F_i ← F_i + (v_i − F_i)/fatigue_days` (EMA of the reduction level). Effective voluntary reduction `v_eff,i = v_i · (1 − fatigue_strength · F_i / voluntary_max_reduction)`, clipped to ≥ 0.
5. **Mandate compliance** (Section 7.9, distancing): maintain `Fm_i ← Fm_i + (mandate_nominal_i − Fm_i)/mandate_fatigue_days`; compliance `κ_i = public_trust · (1 − mandate_fatigue_strength · Fm_i / max(mandate_nominal_i, ε))`, clipped to [0, 1]. When a mandate lifts, `Fm` decays back with the same time constant (fatigue recovers).
6. **Combined contact multiplier**: `m_c,i = (1 − mandate_nominal_i · κ_i) · (1 − v_eff,i)`.
7. **Mobility multipliers** use the mandate's `mobility_reduction · κ_i` and `voluntary_mobility_factor · v_eff,i` in the same multiplicative way.

State and national aggregates in step 1 use living population as the denominator. These formulas and defaults are tunable assumptions; expose them in an "advanced" collapsible in the UI.

### 7.8 Hospital capacity and overflow

- Capacity is **pooled by state**: `cap_state = pop_state/1000 · hospital_beds_available_per_1000 · (1 + surge_state(t))`.
- Occupancy `H_state = Σ_{i in state} Σ_a H_{i,a}` from the start-of-day state.
- Overflow fraction `ofl = max(0, H_state − cap_state)/max(H_state, 1)`.
- Effective hospital fatality for county `i` in that state, age `a`:
  `d_eff = clip(d_a · (1 + (overflow_mortality_multiplier − 1)·ofl) · (1 − treatment_coverage_i · treatment_efficacy), 0, 1)`.

### 7.9 Interventions (decision-maker controls, live)

An **intervention** is an event record:

```json
{
  "id": "uuid",
  "type": "distancing | travel_restriction | testing_isolation | contact_tracing | vaccination | treatment | hospital_surge",
  "scope": "national | state:<fips>",
  "params": { ... },
  "ramp_days": 3,
  "started_tick": 41,
  "ended_tick": null
}
```

Rules:

- User can **start**, **modify** (modification ends the old record and starts a new one at the current tick, so the log stays an immutable history), and **end** interventions at any time, including while paused. Effects apply from the next `step()`.
- **Ramp**: effect strength multiplies by `min(1, (t − started_tick)/ramp_days)` on start, and decays linearly over `ramp_days` after `ended_tick`. Default ramps are listed below; the user can override `ramp_days`.
- **Overlapping scopes** (national plus state, or multiple of the same type) combine as independent effects: for reduction-type effects `1 − Π(1 − r_k)`; for rates/fractions the same independent-combination form.
- Interventions only act on the counties inside their scope.

| Type | Parameters (range, default) | Effect |
|---|---|---|
| `distancing` (lockdown / social distancing) | `contact_reduction` 0–0.9 (0.5), `mobility_reduction` 0–0.9 (0.5); ramp 3 d | Nominal mandate strength `mandate_nominal` = contact reduction; realized through compliance `κ` (Section 7.7). Mobility reduction scales commuting off-diagonals |
| `travel_restriction` | `air_reduction` 0–1 (0.9); ramp 2 d | Scales air flows for origin counties in scope; for state scope also scales flows whose destination is in scope. Applies on top of voluntary air reduction |
| `testing_isolation` | `symptomatic_detection` 0–1 (0.6), `asymptomatic_screening` 0–1 (0), `detection_delay_days` (2), `isolation_effectiveness` 0–1 (0.7); ramp 7 d | Detected fraction ramps toward its target with lag `detection_delay_days`. Isolation reduces infectiousness of Is by `θ_s = detected_s · isolation_effectiveness · κ_test`, where `κ_test = public_trust`; asymptomatic screening reduces Ia analogously |
| `contact_tracing` | `tracing_efficiency` 0–1 (0.5), `capacity_per_100k_per_day` (5); ramp 7 d | Requires `testing_isolation` in an overlapping scope; otherwise no effect (UI shows a warning). Additional reduction of Ia (and E if `ε_E > 0`) by `θ_a = tracing_efficiency · min(1, capacity/new_detected_rate) · detected_s · isolation_effectiveness · public_trust` |
| `vaccination` | `doses_per_100k_per_day` (300), `priority` (oldest-first \| youngest-first \| proportional; oldest-first); ramp 7 d | Only startable on/after `vaccine_available_day`. Doses allocated per county-age pro rata within the priority order, capped by `vaccine_uptake_cap · public_trust · N` cumulative doses per group. Mechanics in step 5.7 |
| `treatment` | `coverage` 0–1 (0.8); ramp 14 d | Only startable on/after `treatment_available_day`. Sets `treatment_coverage` used in Section 7.8 |
| `hospital_surge` | `capacity_increase` 0–2 (0.5); ramp 14 d | Increases `surge_state(t)` for states in scope |

**Availability gating.** Before `vaccine_available_day` / `treatment_available_day`, the UI shows those controls disabled with a "available on day N" note (and "not available in this scenario" if null). The API rejects early starts with a clear 409 error.

### 7.10 Randomness and reproducibility

- `seed_seq = np.random.SeedSequence(seed)`. Spawn two children: `[0]` for seed-county choice, `[1]` for simulation draws (`np.random.default_rng`).
- The simulation generator is consumed in the fixed order of Section 7.6 with fixed array shapes per tick, independent of which interventions are active, so the draw count per tick is constant. (When a flow is irrelevant, still draw with probability 0 or skip using a documented, deterministic rule; never branch on timing.)
- Reproducibility contract: same bundle version + scenario + seed + intervention log (tick-indexed starts/ends) ⇒ identical state at every tick (bitwise on the same platform and NumPy version). Add a test.
- When `seed` is null, generate with `secrets.randbits(63)`, store it in the run, show it prominently in the UI, and include it in saved scenarios/exports as `resolved_seed`.

### 7.11 Metrics and outputs

**Per-tick national series point** (also computed per state; per county see below):
`day, date, S, E, Ia, Is, H, R, D, V, new_infections, new_hospitalizations, new_deaths, active_infections (E+Ia+Is+H), hospital_occupancy, hospital_capacity, r_eff, doses_given_cum, perceived_risk_mean, mean_contact_multiplier`.

**Per-county map metrics** (float32, sent each frame, in canonical county order):

| Index | Metric |
|---|---|
| 0 | active infections per 100k (`(E+Ia+Is+H)/pop·1e5`) |
| 1 | new infections, trailing 7-day sum per 100k |
| 2 | cumulative deaths per 100k |
| 3 | hospitalized per 100k |
| 4 | immune fraction `(R+V)/pop` |

**Stored history** (in memory for the run): national and per-state full series; per-county int32 arrays of four quantities per day: active infections, new infections, hospitalized, cumulative deaths (≈ 50 KB/day). At `max_days = 1825` this is under 100 MB. Document the memory estimate.

**Outbreak-ended condition**: when `E + Ia + Is + H == 0` nationally (and no vaccination/waning would change that), auto-pause, emit an `outbreak_ended` event, and allow the user to continue stepping.

### 7.12 Engine interface (swappable)

```python
class Engine(Protocol):
    def initialize(self, scenario: Scenario, bundle: Bundle) -> RunInfo: ...
        # resolves seed, seed county; returns {resolved_seed, seed_county_index, ...}
    def step(self) -> StepResult: ...
        # advances one tick; returns national point, per-state points, county metrics
    def apply_intervention(self, event: InterventionStart) -> None: ...
    def end_intervention(self, intervention_id: str) -> None: ...
    @property
    def tick(self) -> int: ...
    def county_series(self, county_index: int) -> CountySeries: ...
    def state_series(self, state_fips: str) -> Series: ...
    def national_series(self) -> Series: ...
```

The runner and API depend only on this protocol. The agent-based engine (later) implements the same protocol, possibly with different internal state.

---

## 8. Backend API

All REST payloads are JSON with snake_case. Errors: JSON `{error: {code, message, fields?}}` with appropriate HTTP status (400 validation, 404, 409 conflict such as starting an unavailable intervention, 422 for schema errors). Single-user app, no auth.

### 8.1 Metadata

- `GET /api/meta` → `{version, bundle: {…bundle.json…}, counties: [...], states: [...], age_groups: [...], metric_names: [...], limits, defaults: {scenario defaults}, intervention_catalog: {type → {params schema, defaults, ramp default, scopes}}}`.
- `GET /api/presets` → pathogen presets (Appendix B).
- `GET /api/geo/counties.geojson`, `GET /api/geo/states.geojson` (cacheable, strong ETag).

### 8.2 Simulation lifecycle and control

- `POST /api/sim` body: `{scenario}` → validates, replaces any existing sim, initializes engine at day 0 in `paused` status. Returns `{sim_id, resolved_seed, seed_county: {index, fips, name, state}, derived_stats, status, day}`.
- `GET /api/sim` → current status (or 404 if none).
- `DELETE /api/sim` → discard sim.
- `POST /api/sim/control` body one of:
  - `{action: "play"}`, `{action: "pause"}`, `{action: "step"}` (only when paused; advances exactly one tick)
  - `{action: "set_speed", ticks_per_second: <one of 0.5, 1, 2, 5, 10, 20, 50>}`
- `GET /api/sim/interventions` → full intervention log including ended ones.
- `POST /api/sim/interventions` body `{type, scope, params, ramp_days?}` → queued; returns the record with `started_tick` (the tick at which it will take effect: the current day, since it applies on the next step).
- `PATCH /api/sim/interventions/{id}` → modify (implemented as end + start; returns new record, linking `replaces`).
- `DELETE /api/sim/interventions/{id}` → end intervention at the current tick.
- `GET /api/sim/series?scope=national|state:<fips>|county:<fips>` → full history for that scope (used on selection change and reconnect).
- `GET /api/sim/export?format=csv|json&scope=national|states|counties` → downloads (Section 10).

Status values: `idle` (no sim), `paused`, `running`, `ended` (max_days reached). `outbreak_over` is a flag, not a status.

### 8.3 Saved scenarios

- `GET /api/scenarios` → list `{name, updated_at, path}`.
- `GET /api/scenarios/{name}`, `PUT /api/scenarios/{name}` (create/update, validated, slugged filenames), `DELETE /api/scenarios/{name}`.
- Saved to `${PLAGUE_DATA_DIR}/scenarios/<slug>.json`. Reject path traversal and overwrite protection is by explicit `PUT`.

### 8.4 WebSocket `/ws/sim`

Server → client messages (JSON text unless noted):

- `hello`: `{sim_id|null, status, day, speed, scenario, resolved_seed, seed_county, interventions}` sent on connect.
- `history`: sent on connect when a sim exists: national series arrays so far (columnar: `{day: [...], active_infections: [...], …}`) and the current selection's series.
- `frame` (text): `{day, status, ticks_per_second, national_points: [...points since last frame...], selection_points: [...], states: {fips: {…latest metrics…}}, events: [...]}` followed by a **binary** message: `Float32Array` of length `C × 5` (metric-major or county-major; document and test the layout) holding the county map metrics for the latest tick.
- `event`: `{type: "intervention_started|intervention_ended|status|outbreak_ended|max_days_reached|error", …}`.

Client → server: `{type: "select", scope: "national|state:<fips>|county:<fips>"}` sets which scope's series points are included in `selection_points`.

**Pacing and backpressure.** The runner ticks at `1/ticks_per_second` seconds. The engine step runs in a worker thread; the next tick is scheduled relative to the previous tick's *start* but never overlaps steps. Sim ticks are never skipped. If speed exceeds ~20 ticks/s or the client lags, frames are **coalesced**: at most ~30 frames/s are sent, `national_points` carries all ticks since the last frame, and the county metric array carries only the latest tick. Charts therefore never miss data; the map only shows the latest.

---

## 9. Frontend UI

### 9.1 Layout

```
┌─ Top bar ──────────────────────────────────────────────────────────────┐
│ ▶/⏸  ⏭ Step   Speed [1×  ▾]   Day 41 · 2026-12-10   Seed 8123…  [New]  │
├──────────────────────────────────────┬─────────────────────────────────┤
│                                      │  Tabs: Charts | Interventions    │
│   MAP (county choropleth)            │  (Scenario setup is a full-page  │
│   metric selector, legend, zoom      │   modal/view before first run)   │
│                                      │                                  │
├──────────────────────────────────────┴─────────────────────────────────┤
│ Status line: scope selection, hovered county readout, outbreak status   │
└─────────────────────────────────────────────────────────────────────────┘
```

Desktop-first (≥1280 px wide); must remain usable at 1024 px. Mobile is not a target.

### 9.2 Scenario setup (view shown at launch and via "New")

- Sections: Pathogen (preset dropdown + all parameters), Population & seeding, Public response (with "advanced" collapsible), Mobility, Health system, Countermeasures, Run settings (seed field with "Random" button/placeholder, start date, max days, deterministic toggle).
- Per-age parameters shown as a 5-column row editor with age labels.
- Live **derived stats** panel (Section 7.4).
- Inline validation with field-level messages; "Start" is disabled until valid.
- Buttons: Load scenario (server list + file import), Save scenario (server + file download), Reset to preset.
- A visible note: "Toy model with illustrative parameters; not a forecast."
- On Start: `POST /api/sim`, show a banner with the resolved seed and the seed county, and enter the main view paused at day 0.

### 9.3 Transport bar

- Play/Pause, Step (enabled only while paused), speed selector (0.5×–50× ticks/s equivalents shown as "days per second"), day counter and date, status badge (Paused/Running/Ended/Outbreak over), seed display with copy button, "New scenario" (confirm if a run is in progress).
- Keyboard: Space = play/pause, `.` = step, `[`/`]` = slower/faster.

### 9.4 Map

- deck.gl `OrthographicView` rendering `counties.geojson` (Albers km coordinates) with a `GeoJsonLayer` (fill color from the selected metric via a per-feature color accessor with `updateTriggers`), thin county borders (visible when zoomed in), and a second layer for state outlines. Zoom (wheel/pinch) and pan (drag) with a "Reset view" button. No basemap.
- Metric selector (the five metrics in Section 7.11). Color scale: perceptually uniform and color-blind-safe (e.g., viridis/cividis), a linear/log toggle, and "auto range" vs "fixed range" with sensible fixed ranges per metric. Legend with units.
- Hover: highlight county and show tooltip: county, state, population, and all five metrics for the current tick. Click: select the county (charts switch to that county's scope); Shift-click or a dropdown selects a state; click empty space or press Esc to return to national scope.
- The seed county is outlined and labeled at day 0.
- Rendering target: smooth interaction and updates at 10 map updates/s on the owner's machine with ~3,100 polygons.

### 9.5 Charts (uPlot)

Scope selector shows current scope (National / State / County) with a breadcrumb. Charts (all share an x-axis in days, with vertical markers for intervention start/end events, labeled on hover):

1. **Active infections** (and optionally E/Ia/Is breakdown) — per 100k for state/county, absolute for national, toggle.
2. **Daily new infections, new hospitalizations, new deaths** (7-day smoothing toggle).
3. **Hospitalized vs capacity** (state/national only; county shows hospitalized only).
4. **Cumulative deaths** and **immune fraction**.
5. **R_eff** (national only; labeled approximate) with a reference line at 1.
6. **Behavior** (national): mean contact multiplier and mean perceived risk, showing public response and fatigue over time.

Charts must append incoming points incrementally (no full redraw per frame beyond what uPlot requires) and refetch history when scope changes.

### 9.6 Intervention panel

- Cards for each intervention type: description, scope selector (National or a state dropdown), parameter sliders/inputs with units and defaults, ramp field (advanced), and **Start** button. Vaccination/treatment cards are disabled until their availability day, with a countdown or "not available".
- **Active interventions list** with type, scope, parameters, started day, **Edit** (opens the card prefilled; saving performs modify) and **End**. A collapsed **History** list for ended ones.
- Contact tracing shows a warning when no overlapping `testing_isolation` is active.
- All actions work while paused or running. After an action, the UI shows "takes effect on day N".

### 9.7 Other

- Loading and error states for every request; a clear "disconnected / reconnecting" indicator for the WebSocket with automatic reconnect and state resync.
- Accessibility basics: keyboard-operable controls, visible focus, labels on inputs, color-blind-safe palettes, sufficient contrast. Not a full WCAG audit.

---

## 10. Persistence and export

- **Scenario JSON** (save/load): the Section 7.3 fields plus `schema_version`, `name`, `notes`; `seed` may be null (random) or an integer. A scenario saved after a run SHOULD include `resolved_seed` as a separate informational field; it is used only if the user explicitly chooses "use this seed".
- **Run JSON export**: `{schema_version, bundle_version, scenario, resolved_seed, seed_county, intervention_log, series: {national, states}}`. Replaying a run (re-simulating from scenario + seed + log) is LATER, but the log format must contain everything needed.
- **CSV export**: `national.csv` (one row per day with all national point fields), `states.csv` (long format: `day,state_fips,state_abbr,…`), `counties.csv` (long format: `day,county_fips,active_infections,new_infections,hospitalized,cumulative_deaths`). Include a header comment row or companion JSON with scenario name and seed.
- No database in v1. Saved scenarios and exports live under `${PLAGUE_DATA_DIR}` (default `./var`).

---

## 11. Non-functional requirements

- **Platform:** Linux x86-64/arm64 for deployment; macOS arm64 for development. Python 3.12.
- **Performance targets (full dataset, modern laptop/small server):** engine step median ≤ 20 ms (stretch ≤ 10 ms); UI sustains ≥ 10 ticks/s with map updates and charts without dropped sim ticks; initial page load < 3 s on LAN; WebSocket frame size ≲ 100 KB.
- **Memory:** < 1 GB resident at max_days.
- **Network:** zero outbound calls at runtime. All frontend assets bundled.
- **Security:** default bind `127.0.0.1`; configurable via `PLAGUE_HOST`/`PLAGUE_PORT`. No auth in v1, so document that exposing it beyond a trusted LAN is unsupported. Validate all inputs; sanitize scenario names to slugs; no arbitrary file paths from the client.
- **Config (env vars):** `PLAGUE_HOST` (127.0.0.1), `PLAGUE_PORT` (8000), `PLAGUE_DATA_DIR` (`./var`), `PLAGUE_LOG_LEVEL` (info).
- **Logging:** structured logs for lifecycle events (sim created, seed, control actions, interventions); no per-tick logging at info level.
- **Deployment artifacts (MUST):** multi-stage `Dockerfile` (Node build stage → slim Python runtime copying `frontend/dist` and `data/bundle`), `docker-compose.yml` with a volume for `PLAGUE_DATA_DIR`, and an example `systemd` unit. The README documents both.

---

## 12. Testing and acceptance criteria

**Engine unit/integration tests (pytest) — MUST:**

1. **β calibration:** spectral radius of the calibrated NGM equals `r0` (tolerance 1e-9) for several parameter sets.
2. **Aggregation:** contact-matrix aggregation preserves reciprocity within tolerance at US population weights.
3. **Conservation:** per county/age, compartments sum to a constant at every tick for 365 days in stochastic and deterministic modes; no negatives.
4. **Homogeneous final size:** one county, uniform contacts and equal parameters across ages, no E-stage infectiousness, deterministic mode, large population: final attack rate `z` satisfies `z = 1 − exp(−R0·z)` within 2% (R0 = 2 → ≈ 0.797; R0 = 1.5 → ≈ 0.583).
5. **ODE agreement:** single well-mixed county in deterministic mode agrees with a SciPy `solve_ivp` solution of the corresponding continuous SEIR within a stated tolerance (peak timing within 2 days, peak size within 5%); document why daily discretization causes small differences.
6. **Isolation test:** with zero commuting and zero air travel, an outbreak stays in the seed county (other counties remain exactly 0 infections). With mobility on, it spreads to neighboring counties within a reasonable number of days (assert qualitative behavior only).
7. **Air travel test:** with commuting off and air on, spread appears first in counties near major airports (assert that at least some counties far from the seed become infected well before neighbors-only diffusion could reach them, using fixed seed and deterministic mode).
8. **Reproducibility:** same scenario + seed + intervention log ⇒ identical series (exact equality); different seeds ⇒ different series; the seed county choice is a pure function of the seed.
9. **Intervention monotonicity (deterministic mode):** for the same scenario, a stronger or earlier distancing intervention gives a peak active-infection level and cumulative deaths ≤ the weaker/later one. Same for testing_isolation, travel restrictions (on spread timing), and vaccination.
10. **Ramps and combination:** effects ramp linearly; overlapping national + state interventions combine as `1 − Π(1 − r)`.
11. **Hospital overflow:** with capacity set low, deaths exceed the no-overflow case; pooled by state.
12. **Public response:** with response on, a severe pathogen's contact multiplier falls over time and recovers with fatigue; disabling the severity signal gives multiplier 1. Mandate compliance decays under long mandates.
13. **Vaccination gating:** starting before `vaccine_available_day` returns 409.

**API tests — MUST:** scenario validation errors (field-level), sim create/replace, control actions (step only when paused), intervention lifecycle and log, scenario save/load/delete with slug sanitization, export formats, WebSocket handshake (hello + history + frame + binary payload layout and length).

**Frontend tests — SHOULD:** unit tests for the API client casing boundary and stores; one Playwright smoke test: load app → start preset scenario → play → observe day advance and map/chart update → pause → apply a distancing intervention → step → end intervention.

**Definition of done for v1:** all MUST tests pass; `make data && make build && make run` works from a clean checkout on Linux; the owner can configure a scenario, start it, watch spread on the county map, change speed, pause/step, apply and end national and state interventions, see their markers on charts, save/load scenarios, and export CSV/JSON; the same seed reproduces a run exactly.

---

## 13. Build plan (phases)

**Phase 0 — Scaffolding and data pipeline.** Repo layout, tooling, Makefile, `sources.toml` with verified URLs, `fetch.py`, `build_bundle.py`, bundle loader, bundle sanity tests (counts, alignment, row sums, geometry sizes). Output: committed bundle and a short `docs/data.md`.

**Phase 1 — Single-population engine.** Params, β calibration, age-structured SEIR with all compartments in one node, deterministic and stochastic modes, RNG discipline, conservation/final-size/ODE/reproducibility tests. No geography yet.

**Phase 2 — Metapopulation.** Build `T` from commuting and air, vectorized spatial step, seed county selection, mobility tests (isolation, air). Benchmark step time; optimize if above target.

**Phase 3 — Behavior, hospital, interventions.** Public response, hospital pooling and overflow, intervention events with ramps/scopes/combination, vaccination and treatment gating, `R_eff`, metrics and history storage, monotonicity tests.

**Phase 4 — Runner and API.** Pydantic schemas, REST routes, WebSocket frames with binary payload, pacing/backpressure, history/resync, scenario store, exports, API tests.

**Phase 5 — Frontend.** Vite/Svelte skeleton and API client; scenario form with validation and derived stats; transport bar; map with metric/legend/hover/select/zoom; charts with scope switching and intervention markers; intervention panel; reconnect handling.

**Phase 6 — Polish and deployment.** Save/load/import/export UX, error states, keyboard shortcuts, Dockerfile/compose/systemd, README (setup, data refresh, running, architecture overview), Playwright smoke test, performance pass.

**Phase 7 — LATER (design for, don't build).** See Section 14.

---

## 14. Known limitations and future work

**Limitations to state in the README and UI help:**
- Toy model with illustrative defaults; not calibrated or validated against real outbreaks.
- Exponential residence times produce unrealistically wide timing distributions (Erlang stages would help).
- County-level mixing approximates individuals; no households, schools, or workplaces until the agent-based engine.
- Commuting and air flows are annual/average snapshots: no seasonality, no day-of-week effects, no holidays, no road/rail/other long-distance travel.
- Hospital capacity is a single pooled per-capita number, with no ICU/ventilator distinction.
- No births, non-pathogen deaths, or aging during a run.
- Vaccination is all-or-nothing with an approximate targeting model; no booster, strain change, or waning variants beyond a mean duration.
- Behavior model is a stylized reduced-form (risk signal → contact reduction with fatigue), not an empirically fitted model.

**Future work (v2+), keep the architecture open for these:**
1. **Agent-based engine** behind the same `Engine` protocol, with individual contacts (households, workplaces/schools, community), per-person state, and a richer map (agents or finer aggregates).
2. **Run comparison:** replay from scenario + seed + log; overlay charts for two or more runs; "with vs without intervention" mode.
3. **County-level interventions** and map-based area selection (click-to-select regions).
4. **Erlang sub-stages** for E and I; age-by-age duration distributions.
5. **Additional interventions:** mask mandates, school closures, border/entry screening, targeted vaccination by region.
6. **Seasonality and variants:** time-varying transmissibility, strain emergence with partial immune escape.
7. **Optional basemap** with locally served tiles, county click-to-search, and choosing the seed county on the map.
8. **Real hospital data** (beds by county/state), ICU modeling.
9. **Scripted scenarios:** timelines of pre-programmed events to study "what if we had acted on day X".

---

## Appendix A — Example scenario JSON

```json
{
  "schema_version": 1,
  "name": "Illustrative respiratory pathogen",
  "notes": "Toy scenario; illustrative parameters.",
  "pathogen": {
    "r0": 2.8,
    "incubation_days": 5.0,
    "exposed_relative_infectiousness": 0.25,
    "infectious_days": 6.0,
    "asymptomatic_fraction": [0.5, 0.4, 0.3, 0.25, 0.2],
    "asymptomatic_relative_infectiousness": 0.5,
    "hospitalization_rate": [0.005, 0.03, 0.08, 0.20, 0.35],
    "hospital_days": 8,
    "hospital_fatality": [0.01, 0.03, 0.10, 0.20, 0.35],
    "hospital_relative_infectiousness": 0.0,
    "immunity_duration_days": null,
    "vaccine_immunity_days": null
  },
  "population": {
    "initial_immune_fraction": 0.0,
    "initial_infected": 10,
    "seed_county_mode": "random_population_weighted",
    "seed_county_fips": null
  },
  "response": {
    "public_trust": 0.7,
    "voluntary_max_reduction": 0.45,
    "risk_half_saturation": 25,
    "risk_ema_halflife_days": 5,
    "risk_weights": {"local": 0.4, "state": 0.4, "national": 0.2},
    "deaths_signal_weight": 10,
    "voluntary_mobility_factor": 0.5,
    "fatigue_days": 60,
    "fatigue_strength": 0.5,
    "mandate_fatigue_days": 45,
    "mandate_fatigue_strength": 0.5
  },
  "mobility": {
    "commute_time_fraction": 0.30,
    "air_trip_duration_days": 4,
    "air_travel_scale": 1.0
  },
  "health_system": {
    "hospital_beds_available_per_1000": 1.0,
    "overflow_mortality_multiplier": 2.0
  },
  "countermeasures": {
    "vaccine_available_day": 300,
    "vaccine_efficacy": 0.9,
    "vaccine_uptake_cap": 0.95,
    "treatment_available_day": 150,
    "treatment_efficacy": 0.5
  },
  "run": {
    "seed": null,
    "start_date": "2026-12-01",
    "max_days": 1825,
    "deterministic": false
  }
}
```

## Appendix B — Pathogen presets (illustrative only)

Age groups: 0–17, 18–39, 40–64, 65–79, 80+. Shared defaults unless noted: `asymptomatic_relative_infectiousness` 0.5, `hospital_relative_infectiousness` 0, `immunity_duration_days` null.

| Parameter | Respiratory, COVID-like | Respiratory, seasonal-flu-like | Severe respiratory (hypothetical) |
|---|---|---|---|
| `r0` | 2.8 | 1.3 | 3.5 |
| `incubation_days` | 5 | 2 | 6 |
| `exposed_relative_infectiousness` | 0.25 | 0.2 | 0.5 |
| `infectious_days` | 6 | 4 | 7 |
| `asymptomatic_fraction` | [0.5, 0.4, 0.3, 0.25, 0.2] | [0.3, 0.3, 0.3, 0.3, 0.3] | [0.3, 0.25, 0.2, 0.15, 0.1] |
| `hospitalization_rate` | [0.005, 0.03, 0.08, 0.20, 0.35] | [0.002, 0.002, 0.005, 0.02, 0.05] | [0.03, 0.10, 0.25, 0.45, 0.60] |
| `hospital_days` | 8 | 5 | 10 |
| `hospital_fatality` | [0.01, 0.03, 0.10, 0.20, 0.35] | [0.005, 0.01, 0.03, 0.07, 0.12] | [0.10, 0.20, 0.35, 0.50, 0.60] |

Include a "Custom" preset that starts from the COVID-like values. The UI shows the resulting derived IFR so the user can see what each preset implies, and labels all presets "illustrative".
