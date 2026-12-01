# Implementation decisions

Choices made where SPEC.md was silent, ambiguous, or (after discussion with the owner) changed.

## Agreed with the owner before implementation (2026-11-29)

1. **Daily transition probability is `p = 1/duration`** (geometric residence with mean exactly
   the configured duration) instead of `1 − e^{−rate}`. With `1 − e^{−r}` the mean daily-step
   residence is `1/p ≈ duration + 0.5` days, which makes the realized R0 ~10% above the
   calibrated value and breaks the final-size test. Duration ranges all have minimum 1 day, so
   `p ≤ 1`. The force of infection still uses `p_inf = 1 − exp(−λ)`.
2. **County history stores 8 float32 fields per county per day** (instead of 4 int32) so county
   charts have everything they need and deterministic-mode fractions are kept (~180 MB at 1,825
   days).
3. **Air travel**: gravity fallback by default from FAA CY2019 enplanements (2020–21 traffic was
   pandemic-depressed); a manually downloaded BTS file is used if present.
4. **Prem 75+** contact rates are used for both 65–79's 75–79 part and 80+. The Prem matrix is
   made reciprocal before aggregation.
5. **Detection delay** multiplies the symptomatic isolation effect by `exp(−γ·delay)` (probability
   a case is still infectious when detected), in addition to the ramp.
6. **Ia reduction** combines screening and tracing as `1 − (1 − screening)(1 − tracing)`; tracing
   also applies to E when `ε_E > 0`. Tracing capacity ratio is computed per intervention scope.
7. **Outbreak over (deterministic mode)**: national `E+Ia+Is+H < 1`. In stochastic mode exactly 0.
   For tests/arrival times a county counts as "infected" at ≥ 1 cumulative infection.
8. **Monotonicity tests** use interventions that stay on to the end of the run.
9. Initial infected are split across ages by largest remainder; initial immune counts are
   rounded to integers per county/age (stochastic mode).
10. "Disabling the severity signal" (test 12.12) = `voluntary_max_reduction = 0`.
11. Binary county-metric frames are **metric-major** (`[metric][county]`).
12. RNG: the sequence of generator calls per tick is fixed. NumPy's binomial sampler consumes a
    data-dependent number of underlying random bits, which is still a pure function of the
    state, so runs remain reproducible.

## Data pipeline

- `pyreadr` is not needed: Prem et al. publish the 2021 matrices as CSV too.
- Census refuses the all-states population CSV to scripted clients; the 49 per-state files are
  fetched instead (same data).
- `fetch.py` uses an honest User-Agent. faa.gov refuses it, so the FAA enplanements file is a
  manual download (instructions printed). We do not impersonate a browser.
- **Connecticut**: ACS 2016–2020 commuting uses planning regions. Crosswalked to the 8 2020
  counties by town population using Census's town crosswalk (see docs/data.md).
- Airports matched FAA LID → IATA → `K`+code → keywords (handles renamed codes, e.g. PBI→DJT).
- Gravity model: γ = 1, zero flow for airport pairs < 150 km apart; total scaled to enplanements.
  The air volume used at runtime is `0.65 × enplanements` one-way OD trips per year (illustrative:
  removes connecting/international passengers). Hubs are still overweighted by gravity on
  enplanements; documented limitation.
- Remote counties (no airport within 150 km, 786 counties) use their nearest airport with
  participation weight `exp(−(d − 150)/100)`.
- Commuting to workplaces outside the continental US (~99k workers) is dropped.

## Engine (Phase 1)

- **ODE agreement test (12.5)**: with `p = 1/duration`, the daily model is a forward-Euler
  discretisation of the flows. Its growth rate is ~6% below the continuous SEIR (narrower
  generation-time distribution), which delays the whole epidemic by a near-constant ~6 days
  regardless of duration scale (the offset ≈ ln(N/I0)·δr/r²). The test therefore aligns both
  curves at 1% cumulative incidence and then applies the spec's tolerances (peak timing ≤ 2 days,
  peak size ≤ 5%); it separately bounds the unaligned delay (≤ 8 days) and final-size difference
  (≤ 1%).
- **Final-size test (12.4)** uses equal age-group populations with a uniform contact matrix,
  which makes mixing exactly homogeneous.
- Draws are skipped for array elements where `n = 0` or `p = 0` (state-dependent only).
- Deterministic mode clamps tiny negative values from floating-point rounding to 0.
- The scenario model lives in `plague/scenario.py` (pure Pydantic, no web imports) so the engine
  can use it; `api/schemas.py` re-exports it.
- Response-parameter ranges (spec gives none): trust/strengths/factors 0–1,
  `voluntary_max_reduction` 0–0.95, `risk_half_saturation` (0, 10000], EMA half-life 0.5–120 d,
  fatigue time constants 1–3650 d, `deaths_signal_weight` 0–1000. Mobility:
  `commute_time_fraction` 0–0.5, `air_trip_duration_days` 0.5–30, `air_travel_scale` 0–10.

## Metapopulation (Phase 2)

- **Air part of T** is applied in factored form (`A · ODn · B`, P = 150 airports) and never
  materialised; `alloc_pi ∝ pop_i · W_ip` distributes an airport's passengers over the counties
  in its catchment, for both departures and arrivals (this defines the spec's `share_i`).
  Resident outbound trips are half of the one-way trips leaving a county (symmetric OD: the
  other half are visitors returning home). Within-county air "trips" (both airports' catchments
  contain the same county) are removed from the off-diagonal.
- **State-scope travel restrictions** scale air rows by the origin factor and air columns by the
  destination factor; a flight between two counties of the same restricted state is reduced by
  both (`(1 − r)²`). Commuting is scaled only by origin factors.
- With bundle data and defaults, no county violates `T_ii > 0.5` (minimum 0.84); clipping is
  implemented for extreme `commute_time_fraction`/`air_travel_scale` settings.
- **Long-distance commuting**: ACS county flows include some workers whose workplace county is
  far away (> 1,500 km). They are kept as reported, so commuting is not purely local; in
  deterministic mode it can seed distant counties before air travel does. The air-travel test
  (12.7) therefore compares against a neighbours-only baseline (commuting pairs < 150 km).
- Step time on the full bundle: ~4–5 ms median stochastic, ~2 ms deterministic
  (`tools/bench_engine.py`).

## Behaviour, hospital, interventions (Phase 3)

- **Ramp timing**: an intervention created at day `s` (`started_tick = s`) acts from the step
  `s → s+1` with strength `min(1, (t − s + 1)/ramp_days)`; after `ended_tick = e` it decays as
  `max(0, 1 − (t − e + 1)/ramp_days)`. `ramp_days = 0` means instant on/off.
- **Combination**: reduction-type effects combine as `1 − Π(1 − r_k)` (distancing contact and
  mobility, air origin/destination, symptomatic isolation, screening, detection, tracing,
  treatment coverage). Vaccination dose rates and hospital surge increases are amounts and
  **add up**.
- **Mandate compliance** κ applies to both the contact and mobility parts of distancing. Travel
  restrictions are not subject to compliance (they are enforced at airports).
- **Testing**: `θ_s = detection · isolation_effectiveness · public_trust · (1 − p_γ)^delay` (the
  discrete-time probability a case is still infectious after the delay). Screening reduces Ia the
  same way. **Tracing**: `θ_trace = efficiency · min(1, capacity/detected_rate) · θ_s,county`,
  where `θ_s,county` is the combined testing effect in that county (so tracing without testing
  has no effect, and the delay factor carries over). The detected-case rate is the previous
  day's new symptomatic cases × detection fraction, pooled over the tracing intervention's scope.
  `θ_a = 1 − (1 − screening)(1 − θ_trace)`; `θ_trace` also reduces E (only matters if `ε_E > 0`).
- **Vaccination**: per-county daily budget `rate · pop/1e5`; in stochastic mode budgets are
  floored with a per-intervention fractional carry (deterministic, no RNG). Availability per
  county-age is `min(uptake_cap · trust · N0 − cumulative doses, S + E + Ia + R)`. Oldest- and
  youngest-first fill groups in order; proportional splits by availability. Unused budget is lost.
- **Gating**: vaccination/treatment can start when the current day ≥ the available day.
- **Behaviour signal** uses start-of-day hospital census and the mean of the last 7 days of
  deaths, with living population (everyone not dead, including H) as denominator. EMA weight
  `α = 1 − 2^(−1/half-life)`.
- **Hospital surge** adds to `surge_state` for each state in scope.
- **Monotonicity tests (12.9)**: two effects in this model make "earlier is better" untrue in
  general, so the tests pick configurations where the claim is meaningful:
  1. *Mandate fatigue*: with it on, a mandate started earlier has worn off by the peak and can do
     worse than a later one (day 60 vs 120: later wins). Tests set `mandate_fatigue_strength = 0`.
  2. *Time-shift invariance*: two permanent mandates that both start while the epidemic is tiny
     give nearly the same outcome shifted in time (differences ~0.2%, either sign). The timing
     test compares day 60 vs day 120 (the latter during substantial growth), over 500 days.

## Runner and API (Phase 4)

- **Locking**: every engine access (step, interventions, series, exports) holds one asyncio lock;
  `engine.step()` runs in a worker thread under it. Interventions therefore land between steps
  and record `started_tick = current day`; they act from the next step.
- **Pause** is cooperative: a step in progress completes, then the loop stops (so the day may
  advance by one after a pause request arrives mid-step).
- **Outbreak over**: the first time it happens while running, the runner auto-pauses and emits
  `outbreak_ended`; play/step continue to work afterwards. **max_days**: status becomes `ended`;
  play/step return 409.
- **Error codes**: Pydantic/semantic validation of scenarios and interventions → 400 with
  dotted `fields`; malformed or wrongly typed request bodies (FastAPI schema) → 422
  (`schema_error`); unavailable countermeasures, step while running, ending an ended
  intervention, actions after max_days → 409.
- **WebSocket messages**: `hello`, `history`, `selection` (full series sent in response to a
  client `select`, so the client does not need a separate REST call), `frame` + binary, and
  `event` messages shaped `{"type": "event", "event": "<kind>", ...}`. Frames also list
  step-generated events in `events`. Binary metrics are **metric-major little-endian float32**,
  `5 × C`. Each client has its own sender task and buffers: points accumulate between frames
  (no ticks lost), frames are capped at 30/s, and the map array is only the latest tick.
- **Frame size**: ~20 KB JSON (all 49 states' latest points) + 62 KB binary.
- **Exports**: national/states CSV and run JSON are built under the lock then streamed;
  county exports (large) are streamed while holding the lock. CSVs start with a `# plague
  export; ...` comment row (scenario name, resolved seed, bundle version, seed county).
  `counties.csv` includes all 8 stored county fields (superset of the spec's 4). JSON
  `scope=counties` adds `series.counties`.
- **Saved scenarios**: slug = lowercase alphanumerics joined by `-` (max 80 chars); names
  without letters/digits are rejected; writes are atomic. The list includes `slug` in addition
  to the spec's `{name, updated_at, path}`.
- `GET /api/meta` also returns the scenario JSON schema (for client-side ranges), state
  populations, national population by age, metric labels/units/fixed ranges, and airports.

## Frontend (Phase 5)

- **Generated seeds are 53-bit** (`secrets.randbits(53)`) instead of 63-bit: JavaScript numbers
  cannot represent larger integers exactly, so a 63-bit seed displayed or copied in the browser
  would not reproduce the run. The API still accepts explicit seeds up to 2^63 − 1; the UI
  rejects seeds above `Number.MAX_SAFE_INTEGER`.
- **Casing boundary** (`frontend/src/lib/case.ts`): snake→camel folds only `_` + lowercase letter,
  so keys such as `doses_per_100k_per_day` ↔ `dosesPer_100kPerDay` round-trip losslessly; keys
  without underscores (FIPS codes, `Ia`, `Is`) are untouched. Values are never converted, so
  look-ups keyed by a *value* (metric names, intervention types) convert with `snakeToCamel`.
- Large series and the county-metric array are kept outside Svelte's deep reactivity and
  signalled with version counters.
- Map colour scales: the harm metrics (active infections, new infections, hospitalized,
  cumulative deaths) use a severity ramp ending in red (ColorBrewer YlOrRd, trimmed: no
  near-white low end, no near-black top), so colour itself signals how bad things are; it is
  colour-blind-safe because lightness falls monotonically. Immune fraction, where high is good,
  keeps viridis. Zero values are drawn in a neutral grey (distinct from the lowest positive
  value). The seed-county outline is blue so it stands out on the yellow-red ramp. "Auto" range = 99th percentile of positive county values, so one hot
  county does not wash out the map; "Fixed" uses per-metric ranges from `/api/meta`.
- The seed county is outlined throughout the run and labelled at day 0.
- "Takes effect" messages show day `started_tick + 1`: the intervention acts during the next
  step, so the first day whose results include it is `started_tick + 1`.

## Polish and deployment (Phase 6)

- **History buffers are allocated once per run** at `max_days + 1` days (`np.zeros`, lazily
  paged). Growing them by reallocate-and-copy fragmented the heap: peak RSS for a 1,825-day run
  was 1.67 GB; with preallocation it is ≈ 300 MB.
- Docker: the container binds `0.0.0.0` (needed for port publishing); the compose file publishes
  on the host loopback only. The image runs as a non-root user with `/data` as a volume and a
  health check. uv's image tag matches the local uv version so `uv.lock` is readable.
- Playwright smoke test uses the installed Google Chrome by default (`channel: "chrome"`), so no
  browser download is needed on the development Mac; `PW_CHANNEL=chromium` uses Playwright's
  bundled Chromium after `npx playwright install chromium`.
- `make test` runs pytest, vitest and svelte-check; `make e2e` builds the SPA and runs Playwright.

## Additional pathogen presets (post-v1)

- Six presets were added beyond Appendix B: measles-, smallpox-, SARS-2003-, pneumonic-plague-,
  1918-flu- and Omicron-like. Each one shows something the original three can't: herd-immunity
  thresholds, containment by isolation when there is no presymptomatic spread, the effect of
  treatment, an unusual age pattern, and repeat waves from waning immunity. Values are rough,
  literature-informed illustrations, labelled "illustrative" like the originals.
- Deaths occur only in H, so for very deadly diseases (smallpox, plague) the hospitalization
  rate is set high and stands in for "severe illness"; hospital overflow therefore dominates
  those runs.
- Presets set only pathogen parameters. A preset may carry an optional one-line `note` (shown
  under the preset selector) suggesting related settings, e.g. an initial immune fraction for
  measles.
- Diseases that are not person-to-person (vector-, water-, food-borne, sexual networks) or whose
  key feature is infant severity (pertussis, RSV; the youngest age band is 0–17) were left out.

## Compare mode (post-v1)

- Up to two runs, "a" and "b", share one clock: the runner steps both in each tick (in one
  worker-thread call, under the same lock), and status and speed belong to the session (stored
  on run "a"). Two runs is a deliberate limit.
- **Branching** deep-copies the engine (state, history, interventions and RNG state); the data
  bundle is shared read-only. With no changes the branch reproduces the original exactly, so any
  difference is caused by what the user changed. A branch inherits the interventions active at
  the branch day.
- **Comparing two scenarios** from setup: run "b" always takes run "a"'s run settings (start
  date, length, deterministic) and resolved seed; its own run settings are ignored. Seed-county
  choice depends only on the seed and the seeding settings, so it matches unless B changes them.
- The run pauses automatically when every run's outbreak is over.
- Protocol: single-run messages are unchanged. Compare mode adds a `b` member to hello, history,
  selection and frame messages, a `run` tag on per-run events, and `runs: 2` on frames whose
  binary message then carries run "a" then run "b" metrics. REST: per-run endpoints take
  `?run=a|b` (default a); `POST /api/sim` accepts `scenario_b`; `POST /api/sim/branch` and
  `POST /api/sim/compare/end {keep}` start and end comparisons.
- UI: the A and B maps share one colour range so equal colours mean equal values; the Δ map is
  B − A (negated for immune fraction, where higher is better) on a colour-blind-safe blue/red
  ramp whose midpoint matches the theme. Charts draw a branch only from its branch day, since
  earlier days are shared history. Two maps are shown side by side when the map area is at
  least 1000 px wide, otherwise one map with an A / B / Δ switch; the user can override.
- Playwright now runs with one worker and each test deletes any existing run first, because
  the server holds a single simulation.
