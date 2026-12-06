<script lang="ts">
  // Compare mode: a scoreboard, then one chart per metric with run A (solid) and run B (dashed).
  import type uPlot from "uplot";
  import { snakeToCamel } from "../../lib/case";
  import { RUN_COLORS } from "../../lib/colors";
  import { alignTo, relChange, scoreboard } from "../../lib/compare";
  import { fmtNum } from "../../lib/format";
  import { GLOSSARY as G } from "../../lib/glossary";
  import { ageSlice, normalizeSeries, smooth7, type ChartSeries, type ScopeKind } from "../../lib/series";
  import { sim, type RunState } from "../../lib/stores/sim.svelte";
  import { theme } from "../../lib/stores/theme.svelte";
  import { timeline } from "../../lib/stores/timeline.svelte";
  import type { Term } from "../InfoTip.svelte";
  import UPlotChart, { type Marker } from "./UPlotChart.svelte";

  interface Props {
    kind: ScopeKind;
    usePer100k: boolean;
    smooth: boolean;
    logDaily: boolean;
    nationalPop: number;
    stateFips: string | null;
    age?: number | null; // show one age group only (index into the age groups); null = all ages
    ageLabel?: string | null;
  }
  let { kind, usePer100k, smooth, logDaily, nationalPop, stateFips, age = null, ageLabel = null }: Props = $props();

  const rc = $derived(RUN_COLORS[theme.current]);
  const grey = $derived(theme.current === "dark" ? "rgba(200,205,212,0.7)" : "rgba(80,80,80,0.7)");
  const runA = $derived(sim.a);
  const runB = $derived(sim.b!);
  const nameA = $derived(`A · ${runA.label || "Run A"}`);
  const nameB = $derived(`B · ${runB.label || "Run B"}`);

  function series(r: RunState): ChartSeries {
    const s = normalizeSeries(r.columns(sim.selectionScope), kind, nationalPop);
    return age === null ? s : ageSlice(s, age);
  }
  // With an age filter, per-100k and fractions are within that age group.
  const ageTag = $derived(age !== null && ageLabel ? ` · ages ${ageLabel}` : "");
  const allAgesTag = $derived(age !== null ? " · all ages" : "");
  const sA = $derived.by(() => {
    void runA.nationalVersion;
    void runA.selectionVersion;
    return series(runA);
  });
  const sB = $derived.by(() => {
    void runB.nationalVersion;
    void runB.selectionVersion;
    return series(runB);
  });

  const f = $derived(usePer100k ? 1e5 / (sA.population || 1) : 1);
  const unit = $derived(usePer100k ? "per 100k" : "people");
  const rows = $derived(scoreboard(sA, sB, f));

  function scale(a: (number | null)[] | null, k: number): (number | null)[] {
    return a ? a.map((v) => (v === null || v === undefined ? null : v * k)) : [];
  }
  function posOrNull(a: (number | null)[], log: boolean): (number | null)[] {
    return log ? a.map((v) => (v !== null && v > 0 ? v : null)) : a;
  }
  const sm = (a: number[]) => (smooth ? smooth7(a) : a);

  interface Spec {
    key: string;
    title: string;
    a: (number | null)[];
    b: (number | null)[];
    extra?: { label: string; data: (number | null)[]; dash: number[] }[];
    log?: boolean;
    frac?: boolean;
    refLine?: number;
    info?: Term[];
  }

  const charts = $derived.by<Spec[]>(() => {
    // A branch shares A's history up to the branch day, so B is drawn from that day on only.
    const from = runB.branchedAt ?? -Infinity;
    const B = (arr: (number | null)[]) => alignTo(sA.day, sB.day, arr).map((v, i) => (sA.day[i] < from ? null : v));
    const out: Spec[] = [
      { key: "active", title: `Active infections (${unit})${ageTag}`, a: scale(sA.active, f), b: B(scale(sB.active, f)), info: [G.active] },
      { key: "inf", title: `New infections (${unit})${smooth ? ", 7-day mean" : ""}${ageTag}`, a: posOrNull(scale(sm(sA.newInf), f), logDaily), b: B(posOrNull(scale(sm(sB.newInf), f), logDaily)), log: logDaily },
      { key: "hospNew", title: `New hospitalizations (${unit})${smooth ? ", 7-day mean" : ""}${ageTag}`, a: posOrNull(scale(sm(sA.newHosp), f), logDaily), b: B(posOrNull(scale(sm(sB.newHosp), f), logDaily)), log: logDaily },
      { key: "deathsNew", title: `New deaths (${unit})${smooth ? ", 7-day mean" : ""}${ageTag}`, a: posOrNull(scale(sm(sA.newDeaths), f), logDaily), b: B(posOrNull(scale(sm(sB.newDeaths), f), logDaily)), log: logDaily },
      {
        key: "hosp",
        title: `Hospitalized (${unit})${ageTag}`,
        a: scale(sA.H, f),
        b: B(scale(sB.H, f)),
        info: [G.H],
        extra: sA.hospCap
          ? [
              { label: "Capacity A", data: scale(sA.hospCap, f), dash: [5, 4] },
              { label: "Capacity B", data: B(scale(sB.hospCap, f)), dash: [2, 3] },
            ]
          : undefined,
      },
      { key: "cumD", title: `Cumulative deaths (${unit})${ageTag}`, a: scale(sA.cumDeaths, f), b: B(scale(sB.cumDeaths, f)) },
      { key: "immune", title: `Immune fraction${ageTag}`, a: sA.immune, b: B(sB.immune), frac: true, info: [G.immune] },
    ];
    if (kind === "national") {
      out.push(
        { key: "reff", title: `R_eff (approximate)${allAgesTag}`, a: sA.rEff ?? [], b: B(sB.rEff ?? []), refLine: 1, info: [G.rEff] },
        { key: "mult", title: `Mean contact multiplier${allAgesTag}`, a: sA.mult ?? [], b: B(sB.mult ?? []), frac: true, info: [G.mult] },
      );
    }
    return out;
  });

  function chartData(c: Spec): uPlot.AlignedData {
    return [sA.day, c.a, c.b, ...(c.extra ?? []).map((e) => e.data)] as uPlot.AlignedData;
  }
  function chartSeries(c: Spec): uPlot.Series[] {
    return [
      {},
      { label: nameA, stroke: rc.a, width: 2 },
      { label: nameB, stroke: rc.b, width: 2, dash: [7, 4] },
      ...(c.extra ?? []).map((e) => ({ label: e.label, stroke: grey, width: 1, dash: e.dash })),
    ];
  }

  // Intervention markers, coloured by run; the branch point is a grey line.
  const markers = $derived.by<Marker[]>(() => {
    const meta = sim.meta;
    const out: Marker[] = [];
    const relevant = (scope: string) => kind === "national" || scope === "national" || (stateFips !== null && scope === `state:${stateFips}`);
    for (const [r, letter, color] of [
      [runA, "A", rc.a],
      [runB, "B", rc.b],
    ] as const) {
      for (const iv of r.interventions) {
        if (!relevant(iv.scope)) continue;
        if (iv.ruleId && iv.scope !== "national" && iv.scope !== `state:${stateFips}`) continue; // see ChartsPanel
        // A branch inherits A's earlier interventions; show those once (on A).
        if (letter === "B" && runB.branchedAt !== null && iv.startedTick < runB.branchedAt && runA.interventions.some((x) => x.id === iv.id)) continue;
        const label = meta?.interventionCatalog[snakeToCamel(iv.type)]?.label ?? iv.type;
        const where = iv.scope === "national" ? "national" : (meta?.states.find((x) => `state:${x.fips}` === iv.scope)?.abbr ?? iv.scope);
        out.push({ day: iv.startedTick, label: `${letter}: ▶ ${label} (${where}) day ${iv.startedTick}`, kind: "start", color });
        if (iv.endedTick !== null) out.push({ day: iv.endedTick, label: `${letter}: ■ End ${label} (${where}) day ${iv.endedTick}`, kind: "end", color });
      }
    }
    if (runB.branchedAt !== null) out.push({ day: runB.branchedAt, label: `⑂ B branched from A on day ${runB.branchedAt}`, kind: "end", color: grey });
    // The day the map shows while scrubbing or replaying it (see TimelineBar).
    if (timeline.day !== null) out.push({ day: timeline.day, label: `Map shows day ${timeline.day}`, kind: "start", color: theme.current === "dark" ? "#e3e7ed" : "#1c2430" });
    return out;
  });

  function fmtDelta(a: number | null, b: number | null): string {
    const r = relChange(a, b);
    if (r === null) return b !== null && a === 0 && b > 0 ? "new" : "–";
    if (Math.abs(r) < 0.005) return "same";
    return `${r > 0 ? "+" : "−"}${Math.abs(r * 100) >= 10 ? Math.round(Math.abs(r * 100)) : Math.abs(r * 100).toFixed(1)}%`;
  }
  function deltaClass(a: number | null, b: number | null): string {
    const r = relChange(a, b);
    if (r === null || Math.abs(r) < 0.005) return "";
    return r < 0 ? "better" : "worse";
  }
</script>

<div class="scoreboard" aria-label="Run A vs run B">
  {#if ageTag}<p class="age-note">Ages {ageLabel} only{#if usePer100k}; per 100k of that age group{/if}</p>{/if}
  <table>
    <thead>
      <tr>
        <th></th>
        <th class="ha" title={runA.label}>A</th>
        <th class="hb" title={runB.label}>B</th>
        <th>B vs A</th>
      </tr>
    </thead>
    <tbody>
      {#each rows as r (r.label)}
        <tr>
          <th scope="row">{r.label}{#if usePer100k}<span class="unit"> /100k</span>{/if}</th>
          <td>{fmtNum(r.a)}{#if r.aDay !== undefined && r.aDay !== null}<span class="day"> d{r.aDay}</span>{/if}</td>
          <td>{fmtNum(r.b)}{#if r.bDay !== undefined && r.bDay !== null}<span class="day"> d{r.bDay}</span>{/if}</td>
          <td class={deltaClass(r.a, r.b)}>{fmtDelta(r.a, r.b)}</td>
        </tr>
      {/each}
    </tbody>
  </table>
  <p class="key">
    <span class="sw sa"></span>{nameA}
    <span class="sw sb"></span>{nameB}
  </p>
</div>

{#each charts as c (c.key)}
  <UPlotChart
    title={c.title}
    info={c.info ?? []}
    data={chartData(c)}
    series={chartSeries(c)}
    scales={c.log ? { y: { distr: 3 } } : c.frac ? { y: { range: [0, 1] } } : {}}
    refLine={c.refLine ?? null}
    height={140}
    {markers}
    configKey={`cmp-${c.key}-${c.log}-${usePer100k}-${!!c.extra}-${kind}`}
  />
{/each}

<style>
  .scoreboard {
    margin: 0.2rem 0 0.8rem;
    font-size: 0.8rem;
  }
  .age-note {
    margin: 0 0 0.3rem;
    color: var(--muted);
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-variant-numeric: tabular-nums;
  }
  th,
  td {
    padding: 0.15rem 0.4rem;
    text-align: right;
    border-bottom: 1px solid var(--border);
  }
  th[scope="row"] {
    text-align: left;
    font-weight: normal;
  }
  thead th {
    font-weight: 600;
  }
  .ha {
    color: var(--run-a);
  }
  .hb {
    color: var(--run-b);
  }
  .unit,
  .day {
    color: var(--muted);
    font-size: 0.72rem;
  }
  .day {
    margin-left: 0.3em;
  }
  .better {
    color: var(--better);
    font-weight: 600;
  }
  .worse {
    color: var(--danger);
    font-weight: 600;
  }
  .key {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem 0.8rem;
    align-items: center;
    margin: 0.4rem 0 0;
    color: var(--muted);
  }
  .sw {
    display: inline-block;
    width: 1.4rem;
    height: 0;
    border-top: 2.5px solid;
    margin-right: 0.3rem;
    vertical-align: middle;
  }
  .sa {
    border-color: var(--run-a);
  }
  .sb {
    border-color: var(--run-b);
    border-top-style: dashed;
  }
</style>
