<script lang="ts">
  // Totals so far by age group for the selected scope, at the latest day.
  import { fmtNum } from "../../lib/format";
  import { GLOSSARY as G } from "../../lib/glossary";
  import type { AgeSeries } from "../../lib/series";
  import InfoTip from "../InfoTip.svelte";

  interface Props {
    byAge: AgeSeries;
    labels: string[];
    colors: string[];
    per100k: boolean;
  }
  let { byAge, labels, colors, per100k }: Props = $props();

  function last(arr: (number | null)[]): number {
    for (let i = arr.length - 1; i >= 0; i--) if (arr[i] !== null && arr[i] !== undefined) return arr[i] as number;
    return 0;
  }

  interface Row {
    label: string;
    color: string | null;
    pop: number;
    inf: number;
    hosp: number;
    deaths: number;
  }

  const rows = $derived.by<Row[]>(() => {
    const v = byAge.values;
    const out: Row[] = byAge.pop.map((pop, a) => ({
      label: labels[a] ?? `Age ${a}`,
      color: colors[a] ?? null,
      pop,
      inf: last(v.cumulativeInfections[a]),
      hosp: last(v.cumulativeHospitalizations[a]),
      deaths: last(v.cumulativeDeaths[a]),
    }));
    const sum = (k: "pop" | "inf" | "hosp" | "deaths") => out.reduce((t, r) => t + r[k], 0);
    out.push({ label: "All ages", color: null, pop: sum("pop"), inf: sum("inf"), hosp: sum("hosp"), deaths: sum("deaths") });
    return out;
  });

  const people = (v: number, pop: number) => fmtNum(per100k ? (v * 1e5) / (pop || 1) : v);

  /** Shares span 0.001% to 100%: keep two significant digits for the small ones. */
  function share(num: number, den: number): string {
    if (!(den > 0)) return "–";
    const p = (num / den) * 100;
    if (p === 0) return "0%";
    if (p >= 10) return `${p.toFixed(0)}%`;
    if (p >= 1) return `${p.toFixed(1)}%`;
    return `${p.toPrecision(2)}%`;
  }
</script>

<div class="summary">
  <div class="cap">
    So far, by age{#if per100k}<span class="unit">{" · counts per 100k in each group"}</span>{/if}
    <InfoTip terms={[G.attackRate, G.deathsPerInfection]} label="Definitions for the age table" />
  </div>
  <table>
    <thead>
      <tr>
        <th scope="col">Age</th>
        <th scope="col">Infected</th>
        <th scope="col">Hospitalized</th>
        <th scope="col">Deaths</th>
        <th scope="col" title="Infections so far as a share of the age group">Infected %</th>
        <th scope="col" title="Deaths so far per infection so far">Deaths / inf.</th>
      </tr>
    </thead>
    <tbody>
      {#each rows as r (r.label)}
        <tr class:total={r.color === null}>
          <th scope="row">{#if r.color}<span class="sw" style:background={r.color}></span>{/if}{r.label}</th>
          <td>{people(r.inf, r.pop)}</td>
          <td>{people(r.hosp, r.pop)}</td>
          <td>{people(r.deaths, r.pop)}</td>
          <td>{share(r.inf, r.pop)}</td>
          <td>{share(r.deaths, r.inf)}</td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>

<style>
  .summary {
    margin: 0.2rem 0 0.8rem;
    font-size: 0.8rem;
  }
  .cap {
    font-weight: 600;
    font-size: 0.85rem;
    margin-bottom: 0.15rem;
  }
  .unit {
    font-weight: normal;
    color: var(--muted);
    font-size: 0.75rem;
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
    white-space: nowrap;
  }
  thead th {
    font-weight: 600;
  }
  th[scope="row"],
  thead th:first-child {
    text-align: left;
    font-weight: normal;
  }
  tr.total th,
  tr.total td {
    font-weight: 600;
    border-bottom: none;
  }
  .sw {
    display: inline-block;
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 2px;
    margin-right: 0.35rem;
    vertical-align: -0.05rem;
  }
</style>
