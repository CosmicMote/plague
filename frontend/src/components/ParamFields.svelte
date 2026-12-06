<script lang="ts">
  // The parameter inputs for one intervention type (slider + number, or a select for enums).
  import type { InterventionType } from "../lib/types";

  interface Props {
    type: InterventionType;
    params: Record<string, number | string>;
    errors?: Record<string, string>;
  }
  let { type, params = $bindable(), errors = {} }: Props = $props();
</script>

{#each Object.entries(type.params) as [pk, p] (pk)}
  <label class="row">
    <span>{p.label ?? pk}{p.unit && p.unit !== "fraction" ? ` (${p.unit})` : ""}</span>
    {#if p.kind === "enum"}
      <select bind:value={params[pk]}>
        {#each p.options ?? [] as o (o)}<option value={o}>{o}</option>{/each}
      </select>
    {:else}
      <span class="slider">
        <input type="range" min={p.min} max={p.max} step={p.step ?? 0.01} bind:value={params[pk]} aria-label={p.label ?? pk} />
        <input type="number" min={p.min} max={p.max} step={p.step ?? 0.01} bind:value={params[pk]} aria-label="{p.label ?? pk} value" />
        {#if p.unit === "fraction"}<span class="muted pct">{Math.round(Number(params[pk]) * 100)}%</span>{/if}
      </span>
    {/if}
  </label>
  {#if errors[`params.${pk}`]}<div class="err">{errors[`params.${pk}`]}</div>{/if}
{/each}

<style>
  .row {
    display: grid;
    grid-template-columns: 11rem 1fr;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.8rem;
    margin-bottom: 0.25rem;
  }
  .slider {
    display: flex;
    gap: 0.4rem;
    align-items: center;
  }
  .slider input[type="range"] {
    flex: 1;
  }
  .slider input[type="number"] {
    width: 5.5rem;
  }
  .pct {
    width: 2.5rem;
  }
  .muted {
    color: var(--muted);
  }
  .err {
    color: var(--danger);
    font-size: 0.75rem;
    margin: -0.15rem 0 0.25rem 11.5rem;
  }
</style>
