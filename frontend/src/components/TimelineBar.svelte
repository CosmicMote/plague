<script lang="ts">
  // Under the map: scrub to any past day, replay the run on the map, or return to live.
  import { onDestroy } from "svelte";
  import { sim } from "../lib/stores/sim.svelte";
  import { REPLAY_RATES, timeline } from "../lib/stores/timeline.svelte";

  timeline.attach(
    () => sim.runs,
    () => sim.day,
  );

  // A new run, or starting/ending a comparison, makes the cached days meaningless.
  $effect(() => {
    void sim.a.simId;
    void sim.b?.simId;
    timeline.reset();
  });
  onDestroy(() => timeline.stop());

  const live = $derived(timeline.day === null);
  const shown = $derived(timeline.day ?? sim.day);
  const date = $derived.by(() => {
    void sim.nationalVersion;
    const days = sim.national.day ?? [];
    return days[shown] === shown ? (sim.national.date?.[shown] as string | undefined) : undefined;
  });

  function onSlide(e: Event) {
    timeline.stop();
    timeline.seek(Number((e.currentTarget as HTMLInputElement).value));
  }
  function toggle() {
    if (timeline.playing) timeline.stop();
    else timeline.play();
  }
</script>

<div class="timeline" class:replay={!live} role="group" aria-label="Map timeline">
  <button
    class="play"
    onclick={toggle}
    disabled={sim.day === 0}
    title={live ? "Replay the run on the map from day 0" : timeline.playing ? "Pause the replay" : "Continue the replay"}
    >{live ? "▶ Replay" : timeline.playing ? "⏸ Pause" : "▶ Resume"}</button
  >
  <input
    type="range"
    min="0"
    max={sim.day}
    step="1"
    value={shown}
    oninput={onSlide}
    disabled={sim.day === 0}
    aria-label="Day shown on the map"
    aria-valuetext={`Day ${shown}${live ? " (live)" : ""}`}
  />
  <span class="when">
    <strong>{live ? "Live" : "Replay"}</strong> · day {shown}{#if date}<span class="date">{` · ${date}`}</span>{/if}
  </span>
  <select aria-label="Replay rate" value={timeline.rate} onchange={(e) => timeline.setRate(Number((e.currentTarget as HTMLSelectElement).value))}>
    {#each REPLAY_RATES as r (r)}<option value={r}>{r} days/s</option>{/each}
  </select>
  <button onclick={() => timeline.goLive()} disabled={live} title="Show the latest day">Live</button>
</div>

<style>
  .timeline {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.3rem 0.6rem;
    border-top: 1px solid var(--border);
    background: var(--panel);
    font-size: 0.8rem;
  }
  .timeline.replay {
    box-shadow: inset 3px 0 0 var(--accent);
  }
  input[type="range"] {
    flex: 1;
    min-width: 6rem;
    accent-color: var(--accent);
  }
  .play {
    min-width: 5.6rem;
  }
  .when {
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
    min-width: 11.5rem;
  }
  .date {
    color: var(--muted);
  }
</style>
