<script lang="ts">
  import { snakeToCamel } from "../lib/case";
  import { fmtInt, fmtNum, fmtPct } from "../lib/format";
  import { sim } from "../lib/stores/sim.svelte";
  import { timeline } from "../lib/stores/timeline.svelte";
  import { ui } from "../lib/stores/ui.svelte";

  const meta = $derived(sim.meta);
  const scopeText = $derived.by(() => {
    const s = sim.selectionScope;
    if (!meta) return s;
    if (s.startsWith("state:")) return `State: ${meta.states.find((x) => x.fips === s.slice(6))?.name ?? s}`;
    if (s.startsWith("county:")) {
      const c = meta.counties.find((x) => x.fips === s.slice(7));
      return c ? `County: ${c.name}, ${c.stateAbbr}` : s;
    }
    return "National";
  });

  const hovered = $derived.by(() => {
    void sim.metricsVersion;
    void timeline.version;
    void timeline.day;
    const i = ui.hoveredCounty;
    if (i === null || !meta) return null;
    const c = meta.counties[i];
    const k = meta.metricNames.indexOf(ui.metric);
    const m = timeline.metrics(sim.a); // the map's day, live or replayed
    const v = m ? m[k * meta.counties.length + i] : null;
    const mi = meta.metricInfo[snakeToCamel(ui.metric)];
    return `${c.name}, ${c.stateAbbr} · pop ${fmtInt(c.population)} · ${mi.label}: ${v === null ? "–" : mi.unit === "fraction" ? fmtPct(v, 1) : fmtNum(v) + " " + mi.unit}`;
  });

  const nat = $derived.by(() => {
    void sim.nationalVersion;
    const d = sim.national;
    const n = (d.day ?? []).length;
    if (!n) return null;
    const get = (k: string) => (d[k]?.[n - 1] as number) ?? 0;
    return { active: get("activeInfections"), deaths: get("D"), reff: get("rEff") };
  });
</script>

<footer class="status">
  <span><strong>{scopeText}</strong> <span class="muted">(click map: county · shift-click: state · Esc: national)</span></span>
  <span class="hover">{hovered ?? ""}</span>
  <span>
    {#if nat}
      Active {fmtNum(nat.active)} · Deaths {fmtNum(nat.deaths)} · R_eff≈{nat.reff.toFixed(2)}
    {/if}
    {#if sim.outbreakOver}<strong class="over"> · Outbreak over</strong>{/if}
  </span>
</footer>

<style>
  .status {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
    padding: 0.25rem 0.75rem;
    border-top: 1px solid var(--border);
    background: var(--panel);
    font-size: 0.8rem;
    white-space: nowrap;
    overflow: hidden;
  }
  .hover {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .muted {
    color: var(--muted);
  }
  .over {
    color: var(--info-fg);
  }
</style>
