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
  }
  let { label, unit, max, scale, ramp }: Props = $props();

  const ticks = $derived.by(() => {
    const fracs = [0, 0.25, 0.5, 0.75, 1];
    return fracs.map((f) => ({
      f,
      v: scale === "log" ? Math.pow(10, f * Math.log10(1 + max)) - 1 : f * max,
    }));
  });
</script>

<div class="legend" aria-label="Map legend">
  <div class="title">{label} <span class="unit">({unit}, {scale})</span></div>
  <div class="row">
    <span class="zero" style:background="rgb({MAP_PALETTE[theme.current].zero.slice(0, 3).join(',')})" title="zero"></span>
    <div class="bar" style:background={ramp.css}></div>
  </div>
  <div class="ticks">
    <span class="zero-label">0</span>
    <div class="tickrow">
      {#each ticks as t (t.f)}
        <span style:left="{t.f * 100}%">{unit === "fraction" ? t.v.toFixed(2) : fmtNum(t.v)}{t.f === 1 ? "+" : ""}</span>
      {/each}
    </div>
  </div>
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
</style>
