<script lang="ts">
  import type uPlot from "uplot";
  import { snakeToCamel } from "../../lib/case";
  import { normalizeSeries, scopeKind, smooth7, type AgeField } from "../../lib/series";
  import { ageChart, type ChartSpec } from "../../lib/ageCharts";
  import { AGE_COLORS, CHART_SURFACE } from "../../lib/colors";
  import AgeSummary from "./AgeSummary.svelte";
  import { sim } from "../../lib/stores/sim.svelte";
  import { theme } from "../../lib/stores/theme.svelte";
  import { timeline } from "../../lib/stores/timeline.svelte";
  import UPlotChart, { type Marker } from "./UPlotChart.svelte";
  import CompareCharts from "./CompareCharts.svelte";
  import InfoTip from "../InfoTip.svelte";
  import { GLOSSARY as G } from "../../lib/glossary";

  // Okabe-Ito colour-blind-safe palette ("black" is the neutral ink, lightened in dark mode).
  const C = $derived({
    orange: "#E69F00",
    sky: "#56B4E9",
    green: "#009E73",
    yellow: "#F0E442",
    blue: "#0072B2",
    red: "#D55E00",
    purple: "#CC79A7",
    black: theme.current === "dark" ? "#d6dbe2" : "#333333",
  });


  let per100k = $state<boolean | null>(null); // null = default for scope
  let smooth = $state(true);
  type Breakdown = "none" | "compartment" | "age";
  const BREAKDOWNS: [Breakdown, string][] = [
    ["none", "None"],
    ["compartment", "Compartment"],
    ["age", "Age"],
  ];
  let breakdown = $state<Breakdown>("none");
  let logDaily = $state(true);
  type DailyField = "newInfections" | "newHospitalizations" | "newDeaths";
  const DAILY_FIELDS: [DailyField, string][] = [
    ["newInfections", "Infections"],
    ["newHospitalizations", "Hospitalizations"],
    ["newDeaths", "Deaths"],
  ];
  let ageDaily = $state<DailyField>("newInfections");
  let compareAge = $state<number | null>(null); // compare mode: show one age group (null = all)

  const meta = $derived(sim.meta);
  const kind = $derived(scopeKind(sim.selectionScope));
  const usePer100k = $derived(per100k ?? kind !== "national");
  const nationalPop = $derived(meta ? meta.nationalPopulationByAge.reduce((a, b) => a + b, 0) : 1);

  const scopeInfo = $derived.by(() => {
    const scope = sim.selectionScope;
    if (!meta) return { crumbs: ["National"], stateFips: null as string | null };
    if (scope.startsWith("state:")) {
      const st = meta.states.find((s) => s.fips === scope.slice(6));
      return { crumbs: ["National", st?.name ?? scope], stateFips: st?.fips ?? null };
    }
    if (scope.startsWith("county:")) {
      const c = meta.counties.find((x) => x.fips === scope.slice(7));
      const st = meta.states.find((s) => s.fips === c?.stateFips);
      return { crumbs: ["National", st?.name ?? "", c?.name ?? scope], stateFips: c?.stateFips ?? null };
    }
    return { crumbs: ["National"], stateFips: null };
  });

  const s = $derived.by(() => {
    void sim.nationalVersion;
    void sim.selectionVersion;
    return normalizeSeries(sim.selectionColumns, kind, nationalPop);
  });

  // Breakdowns need national/state data; counties and compare mode always show totals.
  const mode = $derived<Breakdown>(kind === "county" || sim.compare || (breakdown === "age" && !s.byAge) ? "none" : breakdown);
  const ageLabels = $derived((meta?.ageGroups ?? []).map((l) => l.replace("-", "–")));
  const ageStyle = $derived({ labels: ageLabels, colors: AGE_COLORS[theme.current], surface: CHART_SURFACE[theme.current] });
  // Absolute counts stack (the top edge is the familiar total); per-100k rates are lines, each
  // relative to its own age group, so groups can be compared directly.
  const stack = $derived(!usePer100k);
  const ageUnit = $derived(usePer100k ? "per 100k in each group" : "people, stacked");

  /** One metric for every age group in the chart's unit; `tx` runs on raw counts first. */
  function perAge(field: AgeField, tx?: (a: number[]) => number[]): (number | null)[][] {
    const g = s.byAge;
    if (!g) return [];
    return g.values[field].map((arr, a) => scaleArr(tx ? tx(arr) : arr, usePer100k ? 1e5 / (g.pop[a] || 1) : 1));
  }

  const markers = $derived.by<Marker[]>(() => {
    const out: Marker[] = [];
    const relevant = (scope: string) => scope === "national" || (scopeInfo.stateFips !== null && scope === `state:${scopeInfo.stateFips}`) || kind === "national";
    for (const r of sim.interventions) {
      if (!relevant(r.scope)) continue;
      // A rule acting in each state would bury the national charts in markers: show a rule's
      // state interventions only on that state's (or its counties') charts.
      if (r.ruleId && r.scope !== "national" && r.scope !== `state:${scopeInfo.stateFips}`) continue;
      const label = meta?.interventionCatalog[snakeToCamel(r.type)]?.label ?? r.type;
      const where = r.scope === "national" ? "national" : (meta?.states.find((x) => `state:${x.fips}` === r.scope)?.abbr ?? r.scope);
      out.push({ day: r.startedTick, label: `▶ ${label} (${where}) day ${r.startedTick}`, kind: "start" });
      if (r.endedTick !== null) out.push({ day: r.endedTick, label: `■ End ${label} (${where}) day ${r.endedTick}`, kind: "end" });
    }
    // The day the map shows while scrubbing or replaying it (see TimelineBar).
    if (timeline.day !== null) out.push({ day: timeline.day, label: `Map shows day ${timeline.day}`, kind: "start", color: theme.current === "dark" ? "#e3e7ed" : "#1c2430" });
    return out;
  });

  function scaleArr(a: number[] | null, f: number): (number | null)[] {
    return a ? a.map((v) => (v === null ? null : v * f)) : [];
  }
  const f = $derived(usePer100k ? 1e5 / (s.population || 1) : 1);
  const unit = $derived(usePer100k ? "per 100k" : "people");

  function posOrNull(a: (number | null)[]): (number | null)[] {
    return logDaily ? a.map((v) => (v !== null && v > 0 ? v : null)) : a;
  }

  const activeChart = $derived.by<ChartSpec>(() => {
    if (mode === "age") return ageChart(s.day, perAge("activeInfections"), { ...ageStyle, stack });
    if (mode === "compartment" && s.E && s.Ia && s.Is) {
      return {
        data: [s.day, scaleArr(s.E, f), scaleArr(s.Ia, f), scaleArr(s.Is, f), scaleArr(s.H, f)] as uPlot.AlignedData,
        series: [{}, { label: "E", stroke: C.yellow, width: 1.5 }, { label: "Ia", stroke: C.sky, width: 1.5 }, { label: "Is", stroke: C.red, width: 1.5 }, { label: "H", stroke: C.purple, width: 1.5 }],
      };
    }
    return {
      data: [s.day, scaleArr(s.active, f)] as uPlot.AlignedData,
      series: [{}, { label: `Active (${unit})`, stroke: C.red, width: 2, fill: "rgba(213,94,0,0.08)" }],
    };
  });

  const sm = (a: number[]) => (smooth ? smooth7(a) : a);

  const dailyChart = $derived.by<ChartSpec>(() => {
    if (mode === "age") {
      // Stacking on a log axis would distort every band but the bottom one, so log means lines.
      return ageChart(s.day, perAge(ageDaily, sm).map(posOrNull), { ...ageStyle, stack: stack && !logDaily });
    }
    return {
      data: [s.day, posOrNull(scaleArr(sm(s.newInf), f)), posOrNull(scaleArr(sm(s.newHosp), f)), posOrNull(scaleArr(sm(s.newDeaths), f))] as uPlot.AlignedData,
      series: [
        {},
        { label: "New infections", stroke: C.orange, width: 1.5 },
        { label: "New hospitalizations", stroke: C.blue, width: 1.5 },
        { label: "New deaths", stroke: C.black, width: 1.5 },
      ],
    };
  });

  const hospChart = $derived.by<ChartSpec>(() => {
    if (mode === "age") {
      const c = ageChart(s.day, perAge("hospitalized"), { ...ageStyle, stack });
      // Capacity is for the whole population, so it only makes sense against the stacked total.
      if (!stack || !s.hospCap) return c;
      return {
        data: [...c.data, scaleArr(s.hospCap, f)] as uPlot.AlignedData,
        series: [...c.series, { label: "Capacity", stroke: C.black, width: 1, dash: [5, 4] }],
        bands: c.bands,
      };
    }
    if (s.hospCap) {
      return {
        data: [s.day, scaleArr(s.H, f), scaleArr(s.hospCap, f)] as uPlot.AlignedData,
        series: [{}, { label: "Hospitalized", stroke: C.purple, width: 2 }, { label: "Capacity", stroke: C.black, width: 1, dash: [5, 4] }],
      };
    }
    return { data: [s.day, scaleArr(s.H, f)] as uPlot.AlignedData, series: [{}, { label: "Hospitalized", stroke: C.purple, width: 2 }] };
  });

  const ageDeathsChart = $derived.by<ChartSpec | null>(() =>
    mode === "age" ? ageChart(s.day, perAge("cumulativeDeaths"), { ...ageStyle, stack }) : null,
  );
  const ageImmuneChart = $derived.by<ChartSpec | null>(() => {
    const g = s.byAge;
    if (mode !== "age" || !g) return null;
    const frac = g.values.immune.map((arr, a) => arr.map((v) => (v === null ? null : v / (g.pop[a] || 1))));
    return ageChart(s.day, frac, { ...ageStyle, stack: false });
  });

  const deathsChart = $derived({
    data: [s.day, scaleArr(s.cumDeaths, f), s.immune] as uPlot.AlignedData,
    series: [{}, { label: `Cumulative deaths (${unit})`, stroke: C.black, width: 2, scale: "y" }, { label: "Immune fraction", stroke: C.green, width: 2, scale: "frac" }] as uPlot.Series[],
  });
  const twoAxes = (rightLabel: string): uPlot.Axis[] => [
    { size: 30 },
    { size: 56, scale: "y" },
    { size: 46, scale: "frac", side: 1, grid: { show: false }, label: rightLabel, labelSize: 14 },
  ];

  const reffChart = $derived({
    data: [s.day, s.rEff ?? []] as uPlot.AlignedData,
    series: [{}, { label: "R_eff (approximate)", stroke: C.blue, width: 2 }],
  });

  const behaviorChart = $derived({
    data: [s.day, s.mult ?? [], s.risk ?? []] as uPlot.AlignedData,
    series: [{}, { label: "Mean contact multiplier", stroke: C.green, width: 2, scale: "frac" }, { label: "Perceived risk", stroke: C.orange, width: 1.5, scale: "y" }] as uPlot.Series[],
  });

  function selectState(e: Event) {
    const v = (e.target as HTMLSelectElement).value;
    sim.select(v ? `state:${v}` : "national");
  }
  function crumbClick(i: number) {
    if (i === 0) sim.select("national");
    else if (i === 1 && scopeInfo.stateFips) sim.select(`state:${scopeInfo.stateFips}`);
  }
</script>

{#snippet wholePopulation()}
  <!-- No age dimension: shown the same in every breakdown. -->
  {#if kind === "national"}
    <UPlotChart title="R_eff (approximate)" info={[G.rEff]} data={reffChart.data} series={reffChart.series} refLine={1} {markers} configKey="r" />
    <UPlotChart
      title="Public response: contact multiplier and perceived risk"
      info={[G.mult, G.risk]}
      data={behaviorChart.data}
      series={behaviorChart.series}
      scales={{ frac: { range: [0, 1] } }}
      axes={twoAxes("multiplier")}
      {markers}
      configKey="b"
    />
  {/if}
{/snippet}

<div class="charts">
  <div class="scope">
    <nav aria-label="Scope">
      {#each scopeInfo.crumbs as crumb, i (i)}
        {#if i > 0}<span class="sep">›</span>{/if}
        {#if i < scopeInfo.crumbs.length - 1}
          <button class="link" onclick={() => crumbClick(i)}>{crumb}</button>
        {:else}
          <strong>{crumb}</strong>
        {/if}
      {/each}
    </nav>
    <label class="state-pick">
      State
      <select value={scopeInfo.stateFips ?? ""} onchange={selectState}>
        <option value="">National</option>
        {#each meta?.states ?? [] as st (st.fips)}
          <option value={st.fips}>{st.name}</option>
        {/each}
      </select>
    </label>
  </div>
  <div class="toggles">
    <label><input type="checkbox" checked={usePer100k} onchange={(e) => (per100k = (e.target as HTMLInputElement).checked)} /> Per 100k</label>
    <label><input type="checkbox" bind:checked={smooth} /> 7-day smoothing</label>
    <label><input type="checkbox" bind:checked={logDaily} /> Log daily</label>
    {#if kind !== "county" && !sim.compare}
      <span class="seg-wrap">
        <span class="seg-label" id="breakdown-label">Breakdown</span>
        <span class="seg" role="radiogroup" aria-labelledby="breakdown-label">
          {#each BREAKDOWNS as [value, label] (value)}
            <label class:on={breakdown === value}
              ><input type="radio" name="breakdown" {value} bind:group={breakdown} />{label}</label
            >
          {/each}
        </span>
        {#if breakdown === "compartment"}<InfoTip terms={[G.E, G.Ia, G.Is, G.H]} label="Definitions for E, Ia, Is, H" />{/if}
      </span>
    {/if}
    {#if sim.compare && kind !== "county"}
      <label
        >Ages <select bind:value={compareAge}>
          <option value={null}>All</option>
          {#each ageLabels as label, i (i)}<option value={i}>{label}</option>{/each}
        </select></label
      >
    {/if}
  </div>

  {#if s.day.length === 0}
    <p class="muted">No data yet.</p>
  {:else if sim.compare}
    <CompareCharts {kind} {usePer100k} {smooth} {logDaily} {nationalPop} stateFips={scopeInfo.stateFips} age={kind === "county" ? null : compareAge} ageLabel={compareAge === null ? null : (ageLabels[compareAge] ?? null)} />
  {:else if mode === "age" && s.byAge}
    <AgeSummary byAge={s.byAge} labels={ageLabels} colors={ageStyle.colors} per100k={usePer100k} />
    <UPlotChart
      title={`Active infections by age (${ageUnit})`}
      info={stack ? [G.active, G.stacked] : [G.active]}
      data={activeChart.data} series={activeChart.series} bands={activeChart.bands} {markers} configKey={`a-age-${stack}-${kind}`} />
    {#snippet dailyPicker()}
      <span class="chips" role="radiogroup" aria-label="Daily metric by age">
        {#each DAILY_FIELDS as [value, label] (value)}
          <label class:on={ageDaily === value}><input type="radio" name="age-daily" {value} bind:group={ageDaily} />{label}</label>
        {/each}
      </span>
    {/snippet}
    <UPlotChart
      title={`Daily new ${DAILY_FIELDS.find(([v]) => v === ageDaily)?.[1].toLowerCase()} by age (${usePer100k ? ageUnit : stack && !logDaily ? "people, stacked" : "people"}${smooth ? ", 7-day mean" : ""})`}
      controls={dailyPicker}
      data={dailyChart.data}
      series={dailyChart.series}
      bands={dailyChart.bands}
      scales={logDaily ? { y: { distr: 3 } } : {}}
      {markers}
      configKey={`d-age-${logDaily}-${stack}`}
    />
    <UPlotChart
      title={`Hospitalized by age (${ageUnit})${stack && s.hospCap ? " vs capacity" : ""}`}
      info={stack ? [G.H, G.stacked] : [G.H]}
      data={hospChart.data} series={hospChart.series} bands={hospChart.bands} {markers} configKey={`h-age-${stack}-${!!s.hospCap}`} />
    {#if ageDeathsChart}
      <UPlotChart
        title={`Cumulative deaths by age (${ageUnit})`}
        data={ageDeathsChart.data} series={ageDeathsChart.series} bands={ageDeathsChart.bands} {markers} configKey={`cd-age-${stack}`} />
    {/if}
    {#if ageImmuneChart}
      <UPlotChart
        title="Immune fraction by age"
        info={[G.immune]}
        data={ageImmuneChart.data} series={ageImmuneChart.series} scales={{ y: { range: [0, 1] } }} {markers} configKey="im-age" />
    {/if}
    {@render wholePopulation()}
  {:else}
    <UPlotChart
      title="Active infections"
      info={[G.active, G.E, G.Ia, G.Is, G.H]}
      data={activeChart.data} series={activeChart.series} {markers} configKey={`a-${mode}-${usePer100k}-${kind}`} />
    <UPlotChart
      title={`Daily new infections, hospitalizations, deaths${smooth ? " (7-day mean)" : ""}`}
      data={dailyChart.data}
      series={dailyChart.series}
      scales={logDaily ? { y: { distr: 3 } } : {}}
      {markers}
      configKey={`d-${logDaily}-${usePer100k}`}
    />
    <UPlotChart title={s.hospCap ? "Hospitalized vs capacity" : "Hospitalized"} info={[G.H]} data={hospChart.data} series={hospChart.series} {markers} configKey={`h-${!!s.hospCap}-${usePer100k}`} />
    <UPlotChart
      title="Cumulative deaths and immune fraction"
      info={[G.immune]}
      data={deathsChart.data}
      series={deathsChart.series}
      scales={{ frac: { range: [0, 1] } }}
      axes={twoAxes("immune")}
      {markers}
      configKey={`c-${usePer100k}`}
    />
    {@render wholePopulation()}
  {/if}
</div>

<style>
  .charts {
    padding: 0.25rem 0.5rem;
  }
  .scope {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin-bottom: 0.25rem;
  }
  .sep {
    margin: 0 0.3rem;
    color: var(--muted);
  }
  .link {
    background: none;
    border: none;
    color: var(--accent);
    padding: 0;
    cursor: pointer;
    text-decoration: underline;
  }
  .toggles {
    display: flex;
    gap: 0.8rem;
    flex-wrap: wrap;
    font-size: 0.8rem;
    margin-bottom: 0.4rem;
  }
  .state-pick {
    font-size: 0.8rem;
  }
  .seg-wrap {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }
  .seg-label {
    color: var(--muted);
  }
  .seg,
  .chips {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 4px;
    overflow: hidden;
  }
  .seg label,
  .chips label {
    position: relative;
    font-weight: normal;
    padding: 0.1rem 0.5rem;
    cursor: pointer;
    font-size: 0.78rem;
  }
  .seg label + label,
  .chips label + label {
    border-left: 1px solid var(--border);
  }
  .seg label.on,
  .chips label.on {
    background: var(--accent);
    color: var(--bg);
  }
  .seg label:focus-within,
  .chips label:focus-within {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  /* Radios stay in the tab/arrow-key order but are drawn as the segment itself. */
  .seg input,
  .chips input {
    position: absolute;
    opacity: 0;
    width: 1px;
    height: 1px;
    margin: 0;
  }
  .muted {
    color: var(--muted);
  }
</style>
