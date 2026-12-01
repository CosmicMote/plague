<script lang="ts">
  import { MAP_PALETTE, type Ramp, type ScaleType } from "../lib/colors";
  import { theme } from "../lib/stores/theme.svelte";
  import { fmtNum } from "../lib/format";

  interface Props {
    label: string;
    unit: string;
    max: number;
    scale: ScaleType;
    ramp: Ramp;
    /** Δ map: the bar runs from "B better" (left) through "same" to "B worse" (right). */
    diverging?: boolean;
  }
  let { label, unit, max, scale, ramp, diverging = false }: Props = $props();

  const valueAt = (u: number) => (scale === "log" ? Math.pow(10, u * Math.log10(1 + max)) - 1 : u * max);
  const ticks = $derived.by(() => {
    const fracs = [0, 0.25, 0.5, 0.75, 1];
    // Diverging: magnitude grows from the centre out to both ends.
    return fracs.map((f) => ({ f, v: valueAt(diverging ? Math.abs(2 * f - 1) : f) }));
  });
  const fmt = (v: number) => (unit === "fraction" ? v.toFixed(2) : fmtNum(v));
</script>

<div class="legend" aria-label="Map legend">
  <div class="title">{label} <span class="unit">({unit}, {scale})</span></div>
  <div class="row">
    <span class="zero" style:background="rgb({MAP_PALETTE[theme.current].zero.slice(0, 3).join(',')})" title={diverging ? "zero in both runs" : "zero"}></span>
    <div class="bar" style:background={ramp.css}></div>
  </div>
  <div class="ticks">
    <span class="zero-label">0</span>
    <div class="tickrow">
      {#each ticks as t (t.f)}
        <span style:left="{t.f * 100}%">{diverging && t.f === 0.5 ? "same" : fmt(t.v)}{t.f === 1 || (diverging && t.f === 0) ? "+" : ""}</span>
      {/each}
    </div>
  </div>
  {#if diverging}
    <div class="sides"><span class="better">◀ B better</span><span class="worse">B worse ▶</span></div>
  {/if}
</div>

<style>
  .legend {
    background: var(--panel-strong);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.4rem 0.6rem 1.2rem;
    width: 300px;
    font-size: 0.75rem;
  }
  .title {
    font-weight: 600;
    margin-bottom: 0.25rem;
  }
  .unit {
    font-weight: normal;
    color: var(--muted);
  }
  .row {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .zero {
    width: 14px;
    height: 12px;
    border: 1px solid var(--border);
  }
  .bar {
    flex: 1;
    height: 12px;
  }
  .ticks {
    display: flex;
    gap: 6px;
    position: relative;
  }
  .zero-label {
    width: 14px;
    text-align: center;
  }
  .tickrow {
    flex: 1;
    position: relative;
  }
  .tickrow span {
    position: absolute;
    transform: translateX(-50%);
    white-space: nowrap;
  }
  .tickrow span:last-child {
    transform: translateX(-100%);
  }
  .tickrow span:first-child {
    transform: none;
  }
  .sides {
    display: flex;
    justify-content: space-between;
    margin: 1.1rem 0 -0.9rem 20px;
    font-weight: 600;
  }
  .better {
    color: var(--better);
  }
  .worse {
    color: var(--danger);
  }
</style>
