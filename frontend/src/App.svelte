<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "./lib/api";
  import { sim } from "./lib/stores/sim.svelte";
  import { ui } from "./lib/stores/ui.svelte";
  import ChartsPanel from "./components/Charts/ChartsPanel.svelte";
  import InterventionPanel from "./components/InterventionPanel.svelte";
  import MapView from "./components/MapView.svelte";
  import ScenarioForm from "./components/ScenarioForm.svelte";
  import StatusLine from "./components/StatusLine.svelte";
  import TransportBar from "./components/TransportBar.svelte";

  let loadError = $state<string | null>(null);
  let decided = false;

  onMount(async () => {
    try {
      await sim.loadMeta();
    } catch (e) {
      loadError = e instanceof ApiError ? e.message : String(e);
      return;
    }
    sim.start();
  });

  // On the first hello: resume an existing run in the main view, otherwise show setup.
  $effect(() => {
    if (decided || !sim.helloReceived) return;
    decided = true;
    ui.view = sim.simId ? "main" : "setup";
  });

  async function exportRun(format: string, scope: string) {
    window.location.href = `/api/sim/export?format=${format}&scope=${scope}`;
  }

  void api;
</script>

{#if loadError}
  <div class="fatal">
    <h1>Could not reach the server</h1>
    <p>{loadError}</p>
    <button onclick={() => location.reload()}>Retry</button>
  </div>
{:else if !sim.meta || !sim.helloReceived}
  <div class="fatal"><p>Loading…</p></div>
{:else if ui.view === "setup" || !sim.simId}
  <ScenarioForm />
{:else}
  <div class="app">
    <TransportBar />
    {#if ui.banner}
      <div class="banner" role="status">{ui.banner} <button class="x" onclick={() => (ui.banner = null)} aria-label="Dismiss">✕</button></div>
    {/if}
    <main class="body">
      <section class="map"><MapView /></section>
      <section class="side">
        <div class="tabs" role="tablist">
          <button role="tab" aria-selected={ui.tab === "charts"} class:on={ui.tab === "charts"} onclick={() => (ui.tab = "charts")}>Charts</button>
          <button role="tab" aria-selected={ui.tab === "interventions"} class:on={ui.tab === "interventions"} onclick={() => (ui.tab = "interventions")}>
            Interventions{sim.interventions.filter((r) => r.endedTick === null).length ? ` (${sim.interventions.filter((r) => r.endedTick === null).length})` : ""}
          </button>
          <span class="spacer"></span>
          <details class="export">
            <summary>Export</summary>
            <div class="menu">
              <button onclick={() => exportRun("json", "states")}>Run JSON (national + states)</button>
              <button onclick={() => exportRun("csv", "national")}>national.csv</button>
              <button onclick={() => exportRun("csv", "states")}>states.csv</button>
              <button onclick={() => exportRun("csv", "counties")}>counties.csv (large)</button>
              <button onclick={() => exportRun("json", "counties")}>Run JSON + counties (large)</button>
            </div>
          </details>
        </div>
        <div class="tabbody">
          {#if ui.tab === "charts"}<ChartsPanel />{:else}<InterventionPanel />{/if}
        </div>
      </section>
    </main>
    <StatusLine />
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each sim.toasts as t (t.id)}
    <div class="toast {t.kind}">{t.text}</div>
  {/each}
</div>

<style>
  .app {
    display: grid;
    grid-template-rows: auto auto 1fr auto;
    height: 100vh;
  }
  .body {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(400px, 36%);
    min-height: 0;
  }
  .map {
    min-height: 0;
    position: relative;
  }
  .side {
    display: flex;
    flex-direction: column;
    border-left: 1px solid var(--border);
    min-height: 0;
    background: var(--bg);
  }
  .tabs {
    display: flex;
    gap: 0.2rem;
    padding: 0.3rem 0.5rem 0;
    border-bottom: 1px solid var(--border);
    align-items: flex-end;
  }
  .tabs [role="tab"] {
    border-radius: 4px 4px 0 0;
    border-bottom: none;
  }
  .tabs .on {
    background: var(--bg);
    font-weight: 600;
    border-color: var(--accent);
  }
  .spacer {
    flex: 1;
  }
  .export {
    position: relative;
    font-size: 0.85rem;
    margin-bottom: 0.25rem;
  }
  .export summary {
    cursor: pointer;
  }
  .export .menu {
    position: absolute;
    right: 0;
    z-index: 10;
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    padding: 0.4rem;
    border-radius: 4px;
    min-width: 230px;
  }
  .tabbody {
    overflow-y: auto;
    flex: 1;
  }
  .banner {
    background: var(--info-banner-bg);
    border-bottom: 1px solid var(--info-border);
    padding: 0.35rem 0.75rem;
    font-size: 0.85rem;
    display: flex;
    justify-content: space-between;
  }
  .x {
    border: none;
    background: none;
    cursor: pointer;
  }
  .fatal {
    max-width: 40rem;
    margin: 4rem auto;
  }
  .toasts {
    position: fixed;
    right: 1rem;
    bottom: 2.2rem;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    z-index: 100;
    max-width: 28rem;
  }
  .toast {
    background: #1f2937;
    color: white;
    padding: 0.5rem 0.75rem;
    border-radius: 4px;
    font-size: 0.85rem;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
  }
  .toast.error {
    background: #9b1c1c;
  }
  .toast.warn {
    background: #8a5a00;
  }
  @media (max-width: 1200px) {
    .body {
      grid-template-columns: minmax(0, 1fr) 400px;
    }
  }
</style>
