<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { sim } from "../lib/stores/sim.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import ThemeToggle from "./ThemeToggle.svelte";

  let busy = $state(false);
  let copied = $state(false);

  const speeds = $derived(sim.meta?.limits.speeds ?? [0.5, 1, 2, 5, 10, 20, 50]);
  const running = $derived(sim.status === "running");
  const statusLabel = $derived(
    sim.status === "ended"
      ? "Ended"
      : sim.allOutbreaksOver
        ? `${sim.status === "running" ? "Running" : "Paused"} · Outbreak${sim.compare ? "s" : ""} over`
        : sim.status === "running"
          ? "Running"
          : sim.status === "paused"
            ? "Paused"
            : "Idle",
  );

  async function control(body: Record<string, unknown>) {
    busy = true;
    try {
      await api.post("/api/sim/control", body);
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    } finally {
      busy = false;
    }
  }

  const togglePlay = () => control({ action: running ? "pause" : "play" });
  const step = () => control({ action: "step" });
  const setSpeed = (v: number) => {
    sim.speed = v; // optimistic, so repeated [ / ] presses compound
    return control({ action: "set_speed", ticksPerSecond: v });
  };

  function nudgeSpeed(dir: 1 | -1) {
    const i = speeds.indexOf(sim.speed);
    const j = Math.max(0, Math.min(speeds.length - 1, (i < 0 ? 2 : i) + dir));
    if (speeds[j] !== sim.speed) setSpeed(speeds[j]);
  }

  async function copySeed() {
    if (sim.resolvedSeed === null) return;
    try {
      await navigator.clipboard.writeText(String(sim.resolvedSeed));
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      sim.toast("Could not copy (clipboard needs a secure context); select the seed text instead.", "warn");
    }
  }

  async function branch() {
    busy = true;
    try {
      await api.post("/api/sim/branch", {});
      ui.interventionRun = "b";
      ui.tab = "interventions";
      ui.banner = `Branched at day ${sim.day}: run B is an exact copy of run A so far. Interventions you start now apply only to the run selected in the Interventions tab.`;
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    } finally {
      busy = false;
    }
  }

  async function endCompare(keep: "a" | "b", menu: HTMLDetailsElement) {
    menu.open = false;
    busy = true;
    try {
      await api.post("/api/sim/compare/end", { keep });
      ui.interventionRun = "a";
      ui.editingIntervention = null;
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    } finally {
      busy = false;
    }
  }

  let endMenu = $state<HTMLDetailsElement>();

  function newScenario() {
    if ((sim.status === "running" || sim.day > 0) && !window.confirm("Leave this run and set up a new scenario? The current run keeps going until you start a new one.")) return;
    ui.view = "setup";
  }

  function onKey(e: KeyboardEvent) {
    if (ui.view !== "main" || !sim.simId) return;
    const t = e.target as HTMLElement;
    if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
    if (e.key === " ") {
      e.preventDefault();
      togglePlay();
    } else if (e.key === ".") {
      if (!running) step();
    } else if (e.key === "[") nudgeSpeed(-1);
    else if (e.key === "]") nudgeSpeed(1);
    else if (e.key === "Escape") sim.select("national");
  }

  onMount(() => window.addEventListener("keydown", onKey));
  onDestroy(() => window.removeEventListener("keydown", onKey));
</script>

<header class="bar">
  <div class="group">
    <button class="primary" onclick={togglePlay} disabled={busy || !sim.simId || sim.status === "ended"} aria-label={running ? "Pause (Space)" : "Play (Space)"} title={running ? "Pause (Space)" : "Play (Space)"}>
      {running ? "⏸ Pause" : "▶ Play"}
    </button>
    <button onclick={step} disabled={busy || running || !sim.simId || sim.status === "ended"} title="Step one day (.)">⏭ Step</button>
    <label class="speed" title="Speed ([ and ] to change)">
      Speed
      <select value={sim.speed} onchange={(e) => setSpeed(Number((e.target as HTMLSelectElement).value))} disabled={!sim.simId}>
        {#each speeds as v (v)}
          <option value={v}>{v} day{v === 1 ? "" : "s"}/s</option>
        {/each}
      </select>
    </label>
  </div>
  <div class="group day">
    <span class="daynum">Day {sim.day}</span>
    {#if sim.date}<span class="muted">· {sim.date}</span>{/if}
    <span class="badge" class:running class:ended={sim.status === "ended"} class:over={sim.allOutbreaksOver}>{statusLabel}</span>
    {#if sim.b}
      <span class="runs">
        <span class="run run-a" title={sim.a.label}>A · {sim.a.label || "Run A"}</span>
        <span class="vs">vs</span>
        <span class="run run-b" title={sim.b.label}>B · {sim.b.label || "Run B"}</span>
      </span>
    {/if}
  </div>
  <div class="group">
    {#if sim.resolvedSeed !== null}
      <span class="seed">Seed <code>{sim.resolvedSeed}</code></span>
      <button onclick={copySeed} title="Copy seed">{copied ? "Copied" : "Copy"}</button>
    {/if}
    <span class="conn" class:bad={sim.connection !== "open"} title="Live connection">{sim.connection === "open" ? "● Live" : sim.connection === "connecting" ? "○ Connecting…" : "○ Disconnected — reconnecting"}</span>
    {#if sim.b}
      <details class="end" bind:this={endMenu}>
        <summary>End compare</summary>
        <div class="menu">
          <button onclick={() => endCompare("a", endMenu!)} disabled={busy}>Keep A only <span class="muted">(discard B)</span></button>
          <button onclick={() => endCompare("b", endMenu!)} disabled={busy}>Keep B only <span class="muted">(discard A)</span></button>
        </div>
      </details>
    {:else if sim.simId}
      <button onclick={branch} disabled={busy} title="Copy this run at the current day into a second run (B), then try different interventions on each">⑂ Branch</button>
    {/if}
    <button onclick={newScenario}>New scenario</button>
    <ThemeToggle />
  </div>
</header>

<style>
  .bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    padding: 0.4rem 0.75rem;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    flex-wrap: wrap;
  }
  .group {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .daynum {
    font-weight: 700;
    font-size: 1.1rem;
    font-variant-numeric: tabular-nums;
  }
  .badge {
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: var(--chip);
    font-size: 0.8rem;
  }
  .badge.running {
    background: var(--ok-bg);
    color: var(--ok-strong-fg);
  }
  .badge.ended {
    background: var(--chip);
  }
  .badge.over {
    background: var(--info-bg);
    color: var(--info-fg);
  }
  .seed code {
    font-size: 0.85rem;
  }
  .conn {
    font-size: 0.8rem;
    color: var(--ok-fg);
  }
  .conn.bad {
    color: var(--danger);
  }
  .muted {
    color: var(--muted);
  }
  .runs {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    font-size: 0.8rem;
    margin-left: 0.4rem;
  }
  .run {
    max-width: 16rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 0.05rem 0.45rem;
    border-radius: 999px;
    border: 1.5px solid;
    font-weight: 600;
  }
  .run-a {
    border-color: var(--run-a);
    color: var(--run-a);
  }
  .run-b {
    border-color: var(--run-b);
    color: var(--run-b);
  }
  .vs {
    color: var(--muted);
  }
  .end {
    position: relative;
    font-size: 0.85rem;
  }
  .end summary {
    cursor: pointer;
    list-style: none;
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.25rem 0.6rem;
    background: var(--panel-strong);
  }
  .end .menu {
    position: absolute;
    right: 0;
    top: calc(100% + 4px);
    z-index: 20;
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.4rem;
    min-width: 13rem;
    box-shadow: 0 2px 8px var(--shadow);
  }
  .end .menu button {
    text-align: left;
  }
</style>
