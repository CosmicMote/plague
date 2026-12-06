<script lang="ts">
  // Single run: one map. Compare mode: two linked maps side by side when there is room, or one
  // map with an A / B / Δ switch (the user can also pick either layout explicitly).
  import { sim } from "../lib/stores/sim.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import MapView from "./MapView.svelte";
  import TimelineBar from "./TimelineBar.svelte";

  const SPLIT_MIN_WIDTH = 1000; // px of map area; below this two maps get too small

  let width = $state(0);
  const split = $derived(ui.mapLayout === "split" || (ui.mapLayout === "auto" && width >= SPLIT_MIN_WIDTH));
  const labelA = $derived(`A · ${sim.a.label || "Run A"}`);
  const labelB = $derived(`B · ${sim.b?.label || "Run B"}`);
  const singleTitle = $derived(ui.mapShow === "a" ? labelA : ui.mapShow === "b" ? labelB : "Δ  B − A");
</script>

{#snippet layoutButton()}
  <button
    class="layout"
    onclick={() => (ui.mapLayout = split ? "single" : "split")}
    title={split ? "Show one map with an A / B / Δ switch" : "Show runs A and B side by side"}>{split ? "Single map" : "Side by side"}</button
  >
{/snippet}

{#snippet singleToolbar()}
  <div class="seg show" role="radiogroup" aria-label="Map shows">
    <button role="radio" aria-checked={ui.mapShow === "a"} class:on={ui.mapShow === "a"} onclick={() => (ui.mapShow = "a")} title={labelA}>A</button>
    <button role="radio" aria-checked={ui.mapShow === "b"} class:on={ui.mapShow === "b"} onclick={() => (ui.mapShow = "b")} title={labelB}>B</button>
    <button role="radio" aria-checked={ui.mapShow === "delta"} class:on={ui.mapShow === "delta"} onclick={() => (ui.mapShow = "delta")} title="Difference: blue where B is better, red where B is worse">Δ</button>
  </div>
  {@render layoutButton()}
{/snippet}

<div class="area">
  <div class="maps" bind:clientWidth={width}>
    {#if !sim.b}
      <MapView />
    {:else if split}
      <div class="split">
        <div class="pane"><MapView id="a" show="a" title={labelA} toolbar={layoutButton} /></div>
        <div class="pane"><MapView id="b" show="b" title={labelB} controls={false} legend={false} /></div>
      </div>
    {:else}
      <MapView id="single" show={ui.mapShow} title={singleTitle} toolbar={singleToolbar} />
    {/if}
  </div>
  {#if sim.simId}<TimelineBar />{/if}
</div>

<style>
  .area {
    height: 100%;
    display: flex;
    flex-direction: column;
  }
  .maps {
    flex: 1;
    min-height: 0;
    position: relative;
  }
  .split {
    display: grid;
    grid-template-columns: 1fr 1fr;
    height: 100%;
    gap: 2px;
    background: var(--border);
  }
  .pane {
    min-width: 0;
    position: relative;
  }
  .seg {
    display: inline-flex;
  }
  .seg button {
    border-radius: 0;
    min-width: 2rem;
  }
  .seg button:first-child {
    border-radius: 3px 0 0 3px;
  }
  .seg button:last-child {
    border-radius: 0 3px 3px 0;
  }
  .seg button + button {
    margin-left: -1px;
  }
  .seg button.on {
    background: var(--accent);
    color: var(--on-accent);
    border-color: var(--accent);
  }
</style>
