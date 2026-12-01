<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { snakeToCamel, toCamel, toSnake } from "../lib/case";
  import { fmtPct } from "../lib/format";
  import { clone, derivedStats, fieldSpec, getPath, scenarioDiff, todayIso, validateScenario } from "../lib/scenario";
  import { sim } from "../lib/stores/sim.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import ThemeToggle from "./ThemeToggle.svelte";
  import type { Preset, Scenario } from "../lib/types";

  const meta = $derived(sim.meta!);
  let form = $state<Scenario>(initial()); // scenario A (the only one unless comparing)
  // Compare mode: a second scenario B. Run settings are shared, so B's are taken from A.
  // Pre-filled when the current run compares two scenarios (a branch's B equals A, so not then).
  let formB = $state<Scenario | null>(sim.b?.scenario && sim.b.branchedAt === null ? clone(sim.b.scenario) : null);
  let editing = $state<"a" | "b">("a");
  /** The scenario the form is showing. */
  const cur = $derived(editing === "b" && formB ? formB : form);
  let presets = $state<Record<string, Preset>>({});
  let presetKey = $state("");
  let serverErrorsA = $state<Record<string, string>>({});
  let serverErrorsB = $state<Record<string, string>>({});
  const serverErrors = $derived(editing === "b" ? serverErrorsB : serverErrorsA);
  let saved = $state<{ name: string; slug: string; updatedAt: string }[]>([]);
  let loadSlug = $state("");
  let busy = $state(false);
  let showAdvanced = $state(false);
  let fileInput: HTMLInputElement;

  function initial(): Scenario {
    const base = sim.scenario ? clone(sim.scenario) : clone(sim.meta!.defaults);
    if (!sim.scenario) base.run.startDate = todayIso();
    return base;
  }

  const errors = $derived({ ...validateScenario(cur, meta.scenarioSchema), ...serverErrors });
  const errorsA = $derived(Object.keys(validateScenario(form, meta.scenarioSchema)).length);
  const errorsB = $derived(formB ? Object.keys(validateScenario(formB, meta.scenarioSchema)).length : 0);
  const valid = $derived(errorsA === 0 && errorsB === 0);
  const stats = $derived(derivedStats(cur.pathogen, meta.nationalPopulationByAge));
  const diff = $derived(formB ? scenarioDiff(form, formB) : []);

  function setCompare(on: boolean) {
    if (on) {
      const b = clone(form);
      b.name = `${form.name} (B)`;
      formB = b;
      editing = "b";
    } else {
      formB = null;
      editing = "a";
      serverErrorsB = {};
    }
  }

  function humanPath(path: string): string {
    const words = (s: string) => s.replace(/([A-Z])/g, " $1").toLowerCase();
    const [section, ...rest] = path.split(".");
    return `${words(section)} › ${rest.map(words).join(" › ")}`;
  }
  function fmtVal(v: unknown): string {
    if (v === null || v === undefined) return "none";
    if (Array.isArray(v)) return v.join(", ");
    return String(v);
  }
  const countyOptions = $derived(meta.counties.map((c) => ({ fips: c.fips, label: `${c.name}, ${c.stateAbbr} — ${c.fips}` })));
  const seedCountyLabel = $derived(countyOptions.find((c) => c.fips === cur.population.seedCountyFips)?.label ?? "");

  onMount(async () => {
    try {
      const p = await api.get<{ presets: Record<string, Preset>; default: string }>("/api/presets");
      presets = p.presets;
    } catch (e) {
      sim.toast(`Could not load presets: ${(e as Error).message}`, "error");
    }
    refreshSaved();
  });

  async function refreshSaved() {
    try {
      saved = (await api.get<{ scenarios: typeof saved }>("/api/scenarios")).scenarios;
    } catch {
      saved = [];
    }
  }

  function setPath(path: string, value: unknown) {
    const parts = path.split(".");
    let o = cur as unknown as Record<string, unknown>;
    for (const p of parts.slice(0, -1)) o = o[p] as Record<string, unknown>;
    o[parts[parts.length - 1]] = value;
    delete (editing === "b" ? serverErrorsB : serverErrorsA)[path];
  }

  function parseNum(raw: string): number | null {
    return raw.trim() === "" ? null : Number(raw);
  }

  function step(path: string): number {
    const spec = fieldSpec(meta.scenarioSchema, path);
    if (spec.integer) return 1;
    if (spec.max !== undefined && spec.max <= 1) return 0.01;
    return 0.1;
  }

  function rangeHint(path: string): string {
    const s = fieldSpec(meta.scenarioSchema, path);
    const lo = s.min ?? s.exclusiveMin;
    const hi = s.max ?? s.exclusiveMax;
    if (lo === undefined && hi === undefined) return "";
    return `${lo ?? ""}–${hi ?? ""}`;
  }

  function applyPreset(key: string) {
    presetKey = key;
    if (presets[key]) cur.pathogen = clone(presets[key].pathogen);
  }

  async function start() {
    busy = true;
    serverErrorsA = {};
    serverErrorsB = {};
    try {
      const body = formB ? { scenario: form, scenarioB: formB } : { scenario: form };
      const res = await api.post<{ resolvedSeed: number; seedCounty: { name: string; state: string } }>("/api/sim", body);
      const where = `The outbreak begins in ${res.seedCounty.name}, ${res.seedCounty.state}. Paused at day 0 — press Play or Step.`;
      ui.banner = formB
        ? `Started a comparison: A "${form.name}" vs B "${formB.name}", both with seed ${res.resolvedSeed}. ${where}`
        : `Started "${form.name}" with seed ${res.resolvedSeed}. ${where}`;
      ui.interventionRun = "a";
      ui.view = "main";
      ui.tab = "charts";
      sim.select("national");
    } catch (e) {
      if (e instanceof ApiError) {
        const a: Record<string, string> = {};
        const b: Record<string, string> = {};
        for (const [k, v] of Object.entries(e.fields)) {
          if (k.startsWith("scenarioB.")) b[k.slice("scenarioB.".length)] = v;
          else a[k.replace(/^scenario\./, "")] = v;
        }
        serverErrorsA = a;
        serverErrorsB = b;
        if (Object.keys(b).length && !Object.keys(a).length) editing = "b";
        sim.toast(e.message, "error");
      } else sim.toast(String(e), "error");
    } finally {
      busy = false;
    }
  }

  async function saveServer() {
    try {
      const r = await api.put<{ slug: string }>(`/api/scenarios/${encodeURIComponent(cur.name)}`, cur);
      sim.toast(`Saved as "${r.slug}" on the server.`);
      refreshSaved();
    } catch (e) {
      sim.toast(e instanceof ApiError ? `${e.message}${Object.keys(e.fields).length ? ": " + Object.entries(e.fields).map(([k, v]) => `${k} ${v}`).join("; ") : ""}` : String(e), "error");
    }
  }

  function download() {
    const blob = new Blob([JSON.stringify(toSnake(cur), null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${cur.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "scenario"}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function adopt(sc: Scenario) {
    const base = clone(meta.defaults);
    // Shallow-merge sections so older files missing fields still load; the server validates.
    const merged = { ...base, ...sc } as Scenario;
    for (const k of ["pathogen", "population", "response", "mobility", "healthSystem", "countermeasures", "run"] as const) {
      (merged as unknown as Record<string, unknown>)[k] = { ...(base as unknown as Record<string, object>)[k], ...((sc as unknown as Record<string, object>)[k] ?? {}) };
    }
    if (editing === "b" && formB) {
      merged.run = clone(form.run); // run settings stay shared with A
      formB = merged;
      serverErrorsB = {};
    } else {
      form = merged;
      serverErrorsA = {};
    }
    presetKey = "";
  }

  async function loadServer() {
    if (!loadSlug) return;
    try {
      adopt(await api.get<Scenario>(`/api/scenarios/${encodeURIComponent(loadSlug)}`));
      sim.toast(`Loaded "${cur.name}"${formB ? ` into scenario ${editing.toUpperCase()}` : ""}.`);
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    }
  }

  async function deleteServer() {
    if (!loadSlug || !window.confirm(`Delete saved scenario "${loadSlug}"?`)) return;
    try {
      await api.del(`/api/scenarios/${encodeURIComponent(loadSlug)}`);
      loadSlug = "";
      refreshSaved();
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    }
  }

  async function importFile(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (!file) return;
    try {
      adopt(toCamel<Scenario>(JSON.parse(await file.text())));
      sim.toast(`Imported ${file.name}. Check the values, then Start.`);
    } catch (err) {
      sim.toast(`Could not read ${file.name}: ${(err as Error).message}`, "error");
    }
    (e.target as HTMLInputElement).value = "";
  }

  function onCountyInput(e: Event) {
    const v = (e.target as HTMLInputElement).value;
    const m = v.match(/(\d{5})\s*$/);
    setPath("population.seedCountyFips", m ? m[1] : null);
  }
</script>

{#snippet num(path: string, label: string, help = "", nullLabel = "")}
  {@const v = getPath(cur, path) as number | null}
  <div class="field" class:invalid={errors[path]}>
    <label for={path}>{label}</label>
    <div class="input">
      {#if nullLabel}
        <label class="null"><input type="checkbox" checked={v === null} onchange={(e) => setPath(path, (e.target as HTMLInputElement).checked ? null : (fieldSpec(meta.scenarioSchema, path).min ?? 1))} /> {nullLabel}</label>
      {/if}
      {#if !nullLabel || v !== null}
        <input id={path} type="number" step={step(path)} value={v ?? ""} oninput={(e) => setPath(path, parseNum((e.target as HTMLInputElement).value))} />
      {/if}
      <span class="hint">{rangeHint(path)}</span>
    </div>
    {#if help}<div class="help">{help}</div>{/if}
    {#if errors[path]}<div class="err" role="alert">{errors[path]}</div>{/if}
  </div>
{/snippet}

{#snippet ages(path: string, label: string, help = "")}
  {@const arr = getPath(cur, path) as number[]}
  <div class="field ages" class:invalid={Object.keys(errors).some((k) => k.startsWith(path))}>
    <span class="label">{label}</span>
    <div class="agegrid">
      {#each meta.ageGroups as g, i (g)}
        <label>
          <span class="age">{g}</span>
          <input type="number" min="0" max="1" step="0.005" value={arr[i]} aria-label="{label} age {g}" oninput={(e) => { arr[i] = Number((e.target as HTMLInputElement).value); delete serverErrors[`${path}.${i}`]; }} />
        </label>
      {/each}
    </div>
    {#if help}<div class="help">{help}</div>{/if}
    {#each Object.entries(errors).filter(([k]) => k.startsWith(path)) as [k, msg] (k)}<div class="err">{k.slice(path.length + 1) ? `${meta.ageGroups[Number(k.split(".").pop())] ?? ""}: ` : ""}{msg}</div>{/each}
  </div>
{/snippet}

<div class="setup">
  <header class="top">
    <div>
      <h1>Plague — outbreak simulator</h1>
      <p class="note">Toy model with illustrative parameters; not a forecast. Bundle {meta.bundle.version}, {meta.counties.length.toLocaleString()} counties, air travel: {meta.bundle.airTravelMethod}.</p>
    </div>
    <div class="io">
      <label>Saved <select bind:value={loadSlug}><option value="">—</option>{#each saved as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}</select></label>
      <button onclick={loadServer} disabled={!loadSlug}>Load</button>
      <button onclick={deleteServer} disabled={!loadSlug}>Delete</button>
      <button onclick={() => fileInput.click()}>Import file…</button>
      <input bind:this={fileInput} type="file" accept="application/json,.json" hidden onchange={importFile} />
      <button onclick={saveServer} disabled={!cur.name.trim()}>Save to server</button>
      <button onclick={download}>Download JSON</button>
      {#if sim.simId}<button onclick={() => (ui.view = "main")}>Back to current run</button>{/if}
      <ThemeToggle />
    </div>
  </header>

  <div class="cols">
    <div class="main-col">
      <div class="compare-bar">
        <label><input type="checkbox" checked={!!formB} onchange={(e) => setCompare((e.target as HTMLInputElement).checked)} /> Compare two scenarios (A vs B), stepped together</label>
        {#if formB}
          <div class="seg" role="tablist" aria-label="Scenario being edited">
            <button role="tab" aria-selected={editing === "a"} class="tab-a" class:on={editing === "a"} onclick={() => (editing = "a")}>A · {form.name || "Scenario A"}{#if errorsA}<span class="bad"> ({errorsA})</span>{/if}</button>
            <button role="tab" aria-selected={editing === "b"} class="tab-b" class:on={editing === "b"} onclick={() => (editing = "b")}>B · {formB.name || "Scenario B"}{#if errorsB}<span class="bad"> ({errorsB})</span>{/if}</button>
          </div>
          <p class="help">B starts as a copy of A; change what you want to compare. Both runs use A's run settings and the same random seed, so differences come from the scenarios, not chance.</p>
        {/if}
      </div>
      <section>
        <h2>Scenario{formB ? ` ${editing.toUpperCase()}` : ""}</h2>
        <div class="field" class:invalid={errors.name}>
          <label for="name">Name</label>
          <div class="input"><input id="name" type="text" bind:value={cur.name} /></div>
          {#if errors.name}<div class="err">{errors.name}</div>{/if}
        </div>
        <div class="field">
          <label for="notes">Notes</label>
          <div class="input"><textarea id="notes" rows="2" bind:value={cur.notes}></textarea></div>
        </div>
      </section>

      <section>
        <h2>Pathogen</h2>
        <div class="field">
          <label for="preset">Preset (illustrative)</label>
          <div class="input">
            <select id="preset" value={presetKey} onchange={(e) => applyPreset((e.target as HTMLSelectElement).value)}>
              <option value="">— keep current values —</option>
              {#each Object.entries(presets) as [k, p] (k)}<option value={k}>{p.label}</option>{/each}
            </select>
            <button onclick={() => presetKey && applyPreset(presetKey)} disabled={!presetKey}>Reset to preset</button>
          </div>
          {#if presets[presetKey]?.note}<div class="help">{presets[presetKey].note}</div>{/if}
        </div>
        {@render num("pathogen.r0", "R0", "Basic reproduction number in a fully susceptible, unrestricted population")}
        {@render num("pathogen.incubationDays", "Incubation (days)", "Mean time in E")}
        {@render num("pathogen.exposedRelativeInfectiousness", "Presymptomatic infectiousness", "Infectiousness of E relative to symptomatic")}
        {@render num("pathogen.infectiousDays", "Infectious period (days)")}
        {@render ages("pathogen.asymptomaticFraction", "Asymptomatic fraction by age")}
        {@render num("pathogen.asymptomaticRelativeInfectiousness", "Asymptomatic relative infectiousness")}
        {@render ages("pathogen.hospitalizationRate", "Hospitalization rate (of symptomatic) by age")}
        {@render num("pathogen.hospitalDays", "Hospital stay (days)")}
        {@render ages("pathogen.hospitalFatality", "Fatality among hospitalized by age")}
        {@render num("pathogen.hospitalRelativeInfectiousness", "Hospitalized relative infectiousness")}
        {@render num("pathogen.immunityDurationDays", "Natural immunity (days)", "", "Permanent")}
        {@render num("pathogen.vaccineImmunityDays", "Vaccine protection (days)", "", "Permanent")}
      </section>

      <section>
        <h2>Population & seeding</h2>
        {@render num("population.initialImmuneFraction", "Initially immune fraction")}
        {@render num("population.initialInfected", "Initial infections (in E)")}
        <div class="field">
          <label for="seedmode">Seed county</label>
          <div class="input">
            <select id="seedmode" value={cur.population.seedCountyMode} onchange={(e) => setPath("population.seedCountyMode", (e.target as HTMLSelectElement).value)}>
              <option value="random_population_weighted">Random (population-weighted)</option>
              <option value="random_uniform">Random (uniform)</option>
              <option value="fips">Choose a county</option>
            </select>
          </div>
        </div>
        {#if cur.population.seedCountyMode === "fips"}
          <div class="field" class:invalid={errors["population.seedCountyFips"]}>
            <label for="county">County</label>
            <div class="input">
              <input id="county" list="county-list" placeholder="Type a county name…" value={seedCountyLabel} onchange={onCountyInput} />
              <datalist id="county-list">{#each countyOptions as c (c.fips)}<option value={c.label}></option>{/each}</datalist>
            </div>
            {#if errors["population.seedCountyFips"]}<div class="err">{errors["population.seedCountyFips"]}</div>{/if}
          </div>
        {/if}
      </section>

      <section>
        <h2>Public response</h2>
        <p class="help">Always on: people cut contacts as perceived risk rises, with fatigue; mandate compliance also decays.</p>
        {@render num("response.publicTrust", "Public trust", "Scales mandate compliance, testing/isolation and vaccine uptake")}
        {@render num("response.voluntaryMaxReduction", "Max voluntary contact reduction")}
        <button class="link" onclick={() => (showAdvanced = !showAdvanced)} aria-expanded={showAdvanced}>{showAdvanced ? "▾" : "▸"} Advanced response parameters</button>
        {#if showAdvanced}
          {@render num("response.riskHalfSaturation", "Risk half-saturation", "Risk signal (hospitalized + weighted deaths per 100k) at which voluntary reduction is half its maximum")}
          {@render num("response.riskEmaHalflifeDays", "Risk smoothing half-life (days)")}
          {@render num("response.riskWeights.local", "Risk weight: county")}
          {@render num("response.riskWeights.state", "Risk weight: state")}
          {@render num("response.riskWeights.national", "Risk weight: national")}
          {#if errors["response.riskWeights"]}<div class="err">{errors["response.riskWeights"]}</div>{/if}
          {@render num("response.deathsSignalWeight", "Deaths weight in risk signal")}
          {@render num("response.voluntaryMobilityFactor", "Voluntary reduction applied to travel")}
          {@render num("response.fatigueDays", "Fatigue time constant (days)")}
          {@render num("response.fatigueStrength", "Fatigue strength")}
          {@render num("response.mandateFatigueDays", "Mandate fatigue time constant (days)")}
          {@render num("response.mandateFatigueStrength", "Mandate fatigue strength")}
        {/if}
      </section>

      <section>
        <h2>Mobility</h2>
        {@render num("mobility.commuteTimeFraction", "Commuter time in workplace county")}
        {@render num("mobility.airTripDurationDays", "Air trip duration (days)")}
        {@render num("mobility.airTravelScale", "Air travel scale", "Multiplier on baseline air-travel volume")}
      </section>

      <section>
        <h2>Health system</h2>
        {@render num("healthSystem.hospitalBedsAvailablePer_1000", "Beds available per 1,000", "Pooled by state")}
        {@render num("healthSystem.overflowMortalityMultiplier", "Overflow mortality multiplier")}
      </section>

      <section>
        <h2>Countermeasures</h2>
        {@render num("countermeasures.vaccineAvailableDay", "Vaccine available from day", "", "Never")}
        {@render num("countermeasures.vaccineEfficacy", "Vaccine efficacy (all-or-nothing)")}
        {@render num("countermeasures.vaccineUptakeCap", "Vaccine uptake cap", "Multiplied by public trust")}
        {@render num("countermeasures.treatmentAvailableDay", "Treatment available from day", "", "Never")}
        {@render num("countermeasures.treatmentEfficacy", "Treatment efficacy", "Reduction in hospital fatality for treated patients")}
      </section>

      {#if editing === "b" && formB}
      <section>
        <h2>Run settings</h2>
        <p class="help">Shared with scenario A (seed, start date, length, deterministic). Edit them on the A tab.</p>
      </section>
      {:else}
      <section>
        <h2>Run settings</h2>
        <div class="field" class:invalid={errors["run.seed"]}>
          <label for="seed">Seed</label>
          <div class="input">
            <input id="seed" type="number" step="1" placeholder="Random" value={form.run.seed ?? ""} oninput={(e) => setPath("run.seed", parseNum((e.target as HTMLInputElement).value))} />
            <button onclick={() => setPath("run.seed", null)}>Random</button>
            {#if form.resolvedSeed !== null && form.resolvedSeed !== undefined && form.run.seed !== form.resolvedSeed}
              <button onclick={() => setPath("run.seed", form.resolvedSeed)}>Use resolved seed {form.resolvedSeed}</button>
            {/if}
          </div>
          <div class="help">Same seed + scenario + intervention timeline reproduces a run exactly.</div>
          {#if errors["run.seed"]}<div class="err">{errors["run.seed"]}</div>{/if}
        </div>
        <div class="field" class:invalid={errors["run.startDate"]}>
          <label for="start">Start date</label>
          <div class="input"><input id="start" type="date" bind:value={form.run.startDate} /></div>
        </div>
        {@render num("run.maxDays", "Max days")}
        <div class="field">
          <label for="det">Deterministic (expected values)</label>
          <div class="input"><input id="det" type="checkbox" bind:checked={form.run.deterministic} /></div>
        </div>
      </section>
      {/if}
    </div>

    <aside class="side">
      <div class="sticky">
        {#if formB}
          <h2>B differs from A</h2>
          {#if diff.length === 0}
            <p class="small">Nothing yet: B is identical to A. Change some settings on the B tab.</p>
          {:else}
            <ul class="diff">
              {#each diff as d (d.path)}
                <li><span class="dp">{humanPath(d.path)}</span> <span class="dv">{fmtVal(d.a)} → {fmtVal(d.b)}</span></li>
              {/each}
            </ul>
          {/if}
        {/if}
        <h2>Derived{formB ? ` for ${editing.toUpperCase()}` : ""} (illustrative)</h2>
        <table class="stats">
          <thead><tr><th>Age</th><th>IHR</th><th>IFR</th></tr></thead>
          <tbody>
            {#each meta.ageGroups as g, i (g)}
              <tr><td>{g}</td><td>{fmtPct(stats.ihrByAge[i])}</td><td>{fmtPct(stats.ifrByAge[i], 3)}</td></tr>
            {/each}
            <tr class="total"><td>Overall</td><td>{fmtPct(stats.ihrOverall)}</td><td>{fmtPct(stats.ifrOverall, 3)}</td></tr>
          </tbody>
        </table>
        <p class="small">Generation time ≈ {stats.generationTimeDays.toFixed(1)} days (incubation + infectious period). IFR = (1 − asymptomatic) × hospitalization × hospital fatality, weighted by US population.</p>
        <p class="note">Toy model with illustrative parameters; not a forecast.</p>
        <button class="primary big" onclick={start} disabled={!valid || busy}>{busy ? "Starting…" : formB ? "Start comparison" : "Start"}</button>
        {#if !valid}<p class="err">Fix the highlighted fields to start{formB ? ` (A: ${errorsA}, B: ${errorsB})` : ` (${errorsA})`}.</p>{/if}
      </div>
    </aside>
  </div>
</div>

<style>
  .compare-bar {
    margin: 0.6rem 0 0.2rem;
    padding: 0.5rem 0.6rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: var(--panel);
    font-size: 0.85rem;
  }
  .compare-bar .seg {
    display: flex;
    margin-top: 0.45rem;
  }
  .compare-bar .seg button {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    border-radius: 0;
    border-width: 1.5px;
  }
  .compare-bar .seg button:first-child {
    border-radius: 4px 0 0 4px;
  }
  .compare-bar .seg button:last-child {
    border-radius: 0 4px 4px 0;
    margin-left: -1px;
  }
  .compare-bar .tab-a.on {
    border-color: var(--run-a);
    box-shadow: inset 0 -3px 0 var(--run-a);
    font-weight: 600;
  }
  .compare-bar .tab-b.on {
    border-color: var(--run-b);
    box-shadow: inset 0 -3px 0 var(--run-b);
    font-weight: 600;
  }
  .compare-bar .bad {
    color: var(--danger);
  }
  .compare-bar .help {
    margin: 0.4rem 0 0;
  }
  .diff {
    margin: 0 0 0.8rem;
    padding-left: 1rem;
    font-size: 0.78rem;
  }
  .diff li {
    margin-bottom: 0.2rem;
  }
  .dp {
    color: var(--muted);
  }
  .dv {
    font-variant-numeric: tabular-nums;
  }
  .setup {
    max-width: 1200px;
    margin: 0 auto;
    padding: 0.5rem 1rem 3rem;
  }
  .top {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
    align-items: flex-start;
    flex-wrap: wrap;
  }
  h1 {
    margin: 0.4rem 0 0.2rem;
    font-size: 1.4rem;
  }
  h2 {
    font-size: 1rem;
    margin: 1rem 0 0.4rem;
    border-bottom: 1px solid var(--border);
    padding-bottom: 0.2rem;
  }
  .note {
    color: var(--note-fg);
    font-size: 0.85rem;
    margin: 0.2rem 0;
  }
  .io {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    align-items: center;
    font-size: 0.85rem;
  }
  .cols {
    display: grid;
    grid-template-columns: 1fr 300px;
    gap: 1.5rem;
  }
  @media (max-width: 1100px) {
    .cols {
      grid-template-columns: 1fr 260px;
    }
  }
  .field {
    display: grid;
    grid-template-columns: 17rem 1fr;
    gap: 0.1rem 0.8rem;
    align-items: center;
    margin-bottom: 0.35rem;
    font-size: 0.85rem;
  }
  .field .help,
  .field .err {
    grid-column: 2;
  }
  .input {
    display: flex;
    gap: 0.4rem;
    align-items: center;
  }
  .input input[type="number"] {
    width: 8rem;
  }
  .input input[type="text"],
  .input textarea,
  #county {
    width: 100%;
    max-width: 28rem;
  }
  .hint {
    color: var(--muted);
    font-size: 0.75rem;
  }
  .help,
  .small {
    color: var(--muted);
    font-size: 0.75rem;
  }
  .err {
    color: var(--danger);
    font-size: 0.78rem;
  }
  .invalid input {
    border-color: var(--danger);
    background: var(--invalid-bg);
  }
  .ages {
    align-items: start;
  }
  .agegrid {
    display: grid;
    grid-template-columns: repeat(5, 5.2rem);
    gap: 0.3rem;
  }
  .agegrid label {
    display: flex;
    flex-direction: column;
    font-size: 0.72rem;
  }
  .agegrid input {
    width: 100%;
  }
  .age {
    color: var(--muted);
  }
  .null {
    font-size: 0.8rem;
    white-space: nowrap;
  }
  .side .sticky {
    position: sticky;
    top: 0.5rem;
  }
  .stats {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.82rem;
  }
  .stats th,
  .stats td {
    text-align: right;
    padding: 0.15rem 0.3rem;
    border-bottom: 1px solid var(--border);
  }
  .stats th:first-child,
  .stats td:first-child {
    text-align: left;
  }
  .total td {
    font-weight: 700;
  }
  .big {
    width: 100%;
    font-size: 1.05rem;
    padding: 0.6rem;
    margin-top: 0.5rem;
  }
  .link {
    background: none;
    border: none;
    color: var(--accent);
    cursor: pointer;
    padding: 0.2rem 0;
    margin-bottom: 0.3rem;
  }
</style>
