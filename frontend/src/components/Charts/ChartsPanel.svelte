<script lang="ts">
  import type uPlot from "uplot";
  import { snakeToCamel } from "../../lib/case";
  import { normalizeSeries, scopeKind, smooth7 } from "../../lib/series";
  import { sim } from "../../lib/stores/sim.svelte";
  import { theme } from "../../lib/stores/theme.svelte";
  import UPlotChart, { type Marker } from "./UPlotChart.svelte";
  import InfoTip, { type Term } from "../InfoTip.svelte";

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

  // Glossary shown from the ⓘ icons next to chart titles.
  const G = {
    E: { term: "E — Exposed", def: "Infected but still incubating; not yet showing symptoms and (by default) not yet contagious." },
    Ia: { term: "Ia — Infectious, asymptomatic", def: "Contagious without symptoms. Spreads less than symptomatic cases (half as much by default) and is only caught by testing or contact tracing." },
    Is: { term: "Is — Infectious, symptomatic", def: "Contagious and showing symptoms. Can be isolated; some go on to need hospital care." },
    H: { term: "H — Hospitalized", def: "Currently in hospital. No longer mixing in the community; may recover or die." },
    active: { term: "Active infections", def: "Everyone currently infected: E + Ia + Is + H." },
    rEff: {
      term: "R_eff — Effective reproduction number",
      def: "Average number of people each infected person goes on to infect, given today's immunity, behaviour and interventions. Above 1 the epidemic grows; below 1 it shrinks. Approximate: computed for the nation as a whole, ignoring geography.",
    },
    immune: { term: "Immune fraction", def: "Share of the population that is recovered or vaccinated (R + V)." },
    mult: { term: "Mean contact multiplier", def: "Average contact level relative to normal (1 = normal, 0.6 = 40% fewer contacts), combining voluntary caution and mandates, both eroded by fatigue." },
    risk: { term: "Perceived risk", def: "How dangerous people think things are, driven by recent local, state and national hospitalizations and deaths. Higher risk makes people cut contacts voluntarily." },
  } satisfies Record<string, Term>;

  let per100k = $state<boolean | null>(null); // null = default for scope
  let smooth = $state(true);
  let breakdown = $state(false);
  let logDaily = $state(true);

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

  const markers = $derived.by<Marker[]>(() => {
    const out: Marker[] = [];
    const relevant = (scope: string) => scope === "national" || (scopeInfo.stateFips !== null && scope === `state:${scopeInfo.stateFips}`) || kind === "national";
    for (const r of sim.interventions) {
      if (!relevant(r.scope)) continue;
      const label = meta?.interventionCatalog[snakeToCamel(r.type)]?.label ?? r.type;
      const where = r.scope === "national" ? "national" : (meta?.states.find((x) => `state:${x.fips}` === r.scope)?.abbr ?? r.scope);
      out.push({ day: r.startedTick, label: `▶ ${label} (${where}) day ${r.startedTick}`, kind: "start" });
      if (r.endedTick !== null) out.push({ day: r.endedTick, label: `■ End ${label} (${where}) day ${r.endedTick}`, kind: "end" });
    }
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

  const activeChart = $derived.by(() => {
    if (breakdown && s.E && s.Ia && s.Is) {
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

  const dailyChart = $derived.by(() => {
    const sm = (a: number[]) => (smooth ? smooth7(a) : a);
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

  const hospChart = $derived.by(() => {
    if (s.hospCap) {
      return {
        data: [s.day, scaleArr(s.H, f), scaleArr(s.hospCap, f)] as uPlot.AlignedData,
        series: [{}, { label: "Hospitalized", stroke: C.purple, width: 2 }, { label: "Capacity", stroke: C.black, width: 1, dash: [5, 4] }],
      };
    }
    return { data: [s.day, scaleArr(s.H, f)] as uPlot.AlignedData, series: [{}, { label: "Hospitalized", stroke: C.purple, width: 2 }] };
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
    {#if kind !== "county"}<span><label><input type="checkbox" bind:checked={breakdown} /> E/Ia/Is/H breakdown</label><InfoTip terms={[G.E, G.Ia, G.Is, G.H]} label="Definitions for E, Ia, Is, H" /></span>{/if}
  </div>

  {#if s.day.length === 0}
    <p class="muted">No data yet.</p>
  {:else}
    <UPlotChart
      title="Active infections"
      info={[G.active, G.E, G.Ia, G.Is, G.H]}
      data={activeChart.data} series={activeChart.series} {markers} configKey={`a-${breakdown}-${usePer100k}-${kind}`} />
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
  .muted {
    color: var(--muted);
  }
</style>
