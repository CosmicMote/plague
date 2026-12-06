<script lang="ts">
  // Form for a new automatic rule: which intervention, where, when it starts and when it ends.
  import { api, ApiError } from "../lib/api";
  import { camelToSnake } from "../lib/case";
  import { describeRule, isFraction, metricInfo, SUGGESTED_START } from "../lib/rules";
  import { sim, type RunKey } from "../lib/stores/sim.svelte";
  import type { InterventionType, Rule } from "../lib/types";
  import ParamFields from "./ParamFields.svelte";

  interface Props {
    targets: RunKey[]; // runs to add the rule to (two with "both runs" in compare mode)
    onDone: () => void;
  }
  let { targets, onDone }: Props = $props();

  const meta = $derived(sim.meta!);
  const catalog = $derived(Object.entries(meta.interventionCatalog) as [string, InterventionType][]);
  const metrics = $derived(Object.keys(meta.ruleMetrics).map(camelToSnake));

  function defaultsFor(key: string): { params: Record<string, number | string>; ramp: number } {
    const t = meta.interventionCatalog[key];
    const params: Record<string, number | string> = {};
    for (const [k, p] of Object.entries(t?.params ?? {})) params[k] = p.default;
    return { params, ramp: t?.rampDays ?? 0 };
  }

  // Thresholds are held in display units: percent for fraction metrics.
  const shown = (metric: string, v: number) => (isFraction(meta, metric) ? +(v * 100).toFixed(2) : v);
  const wire = (metric: string, v: number) => (isFraction(meta, metric) ? v / 100 : v);

  let type = $state("distancing");
  let params = $state(defaultsFor("distancing").params);
  let ramp = $state(defaultsFor("distancing").ramp);
  let where = $state("each_state"); // "national" | "each_state" | state FIPS
  let startKind = $state<"metric" | "day">("metric");
  let startDay = $state(sim.day);
  let startMetric = $state("hospitalized_per_100k");
  let startAbove = $state(SUGGESTED_START.hospitalized_per_100k);
  let endKind = $state<"metric" | "after" | "never">("metric");
  let endAfter = $state(30);
  let endMetric = $state("hospitalized_per_100k");
  let endBelow = $state(SUGGESTED_START.hospitalized_per_100k / 4);
  let repeat = $state(true);
  let label = $state("");
  let errors = $state<Record<string, string>>({});
  let busy = $state(false);

  function setType(key: string) {
    type = key;
    ({ params, ramp } = defaultsFor(key));
  }

  function setStartMetric(m: string) {
    const follow = endMetric === startMetric;
    startMetric = m;
    startAbove = shown(m, SUGGESTED_START[m] ?? 1);
    if (follow) {
      endMetric = m;
      endBelow = shown(m, (SUGGESTED_START[m] ?? 1) / 4);
    }
  }

  const canRepeat = $derived(startKind === "metric" && endKind !== "never");
  const scope = $derived(where === "national" || where === "each_state" ? where : `state:${where}`);

  const body = $derived({
    type: camelToSnake(type),
    scope,
    params,
    rampDays: ramp,
    label,
    startDay: startKind === "day" ? startDay : null,
    startMetric: startKind === "metric" ? startMetric : null,
    startAbove: startKind === "metric" ? wire(startMetric, startAbove) : null,
    endAfterDays: endKind === "after" ? endAfter : null,
    endMetric: endKind === "metric" ? endMetric : null,
    endBelow: endKind === "metric" ? wire(endMetric, endBelow) : null,
    repeat: canRepeat && repeat,
  });

  // The same sentence the rules list will show.
  const preview = $derived(describeRule({ ...body, id: "", createdTick: 0, units: {} } as unknown as Rule, meta));

  async function submit() {
    busy = true;
    errors = {};
    try {
      for (const key of targets) {
        await api.post<Rule>(`/api/sim/rules${sim.runQuery(key)}`, body);
      }
      const where = targets.length > 1 ? " to both runs" : sim.b ? ` to run ${targets[0].toUpperCase()}` : "";
      sim.toast(`Rule added${where}. It is checked at the end of every day.`);
      onDone();
    } catch (e) {
      if (e instanceof ApiError) {
        errors = e.fields;
        // Field problems are shown next to the fields; only report the rest here.
        if (!Object.keys(e.fields).length) sim.toast(e.message, "error");
      } else sim.toast(String(e), "error");
    } finally {
      busy = false;
    }
  }

  function unitHint(metric: string): string {
    return isFraction(meta, metric) ? "% of beds" : metricInfo(meta, metric).unit;
  }
</script>

<fieldset class="rule-form" disabled={busy}>
  <label class="row">
    <span>Intervention</span>
    <select value={type} onchange={(e) => setType((e.currentTarget as HTMLSelectElement).value)} aria-label="Rule intervention">
      {#each catalog as [key, t] (key)}<option value={key}>{t.label}</option>{/each}
    </select>
  </label>
  {#if errors.type}<div class="err">{errors.type}</div>{/if}
  <label class="row">
    <span>Where</span>
    <select bind:value={where} aria-label="Rule area">
      <option value="each_state">Each state separately</option>
      <option value="national">National</option>
      {#each meta.states as st (st.fips)}<option value={st.fips}>{st.name}</option>{/each}
    </select>
  </label>
  {#if where === "each_state"}<p class="hint">Each state is watched on its own numbers and gets its own intervention.</p>{/if}

  <div class="row top">
    <span>Starts</span>
    <span class="cond">
      <select bind:value={startKind} aria-label="Start condition">
        <option value="metric">when a measure rises above</option>
        <option value="day">on a day</option>
      </select>
      <span class="line">
        {#if startKind === "day"}
          <span class="muted">day</span>
          <input type="number" min={sim.day} step="1" bind:value={startDay} aria-label="Start day" />
        {:else}
          <select value={startMetric} onchange={(e) => setStartMetric((e.currentTarget as HTMLSelectElement).value)} aria-label="Start measure">
            {#each metrics as m (m)}<option value={m}>{metricInfo(meta, m).label}</option>{/each}
          </select>
          <input type="number" min="0" step="any" bind:value={startAbove} aria-label="Start threshold" />
          <span class="muted unit">{unitHint(startMetric)}</span>
        {/if}
      </span>
    </span>
  </div>
  {#each ["start", "startDay", "startMetric", "startAbove"] as k (k)}{#if errors[k]}<div class="err">{errors[k]}</div>{/if}{/each}

  <div class="row top">
    <span>Ends</span>
    <span class="cond">
      <select bind:value={endKind} aria-label="End condition">
        <option value="metric">when a measure falls below</option>
        <option value="after">after a number of days</option>
        <option value="never">never (until you end it)</option>
      </select>
      {#if endKind !== "never"}
        <span class="line">
          {#if endKind === "after"}
            <input type="number" min="1" step="1" bind:value={endAfter} aria-label="End after days" /><span class="muted">days</span>
          {:else}
            <select bind:value={endMetric} aria-label="End measure">
              {#each metrics as m (m)}<option value={m}>{metricInfo(meta, m).label}</option>{/each}
            </select>
            <input type="number" min="0" step="any" bind:value={endBelow} aria-label="End threshold" />
            <span class="muted unit">{unitHint(endMetric)}</span>
          {/if}
        </span>
      {/if}
    </span>
  </div>
  {#each ["end", "endAfterDays", "endMetric", "endBelow"] as k (k)}{#if errors[k]}<div class="err">{errors[k]}</div>{/if}{/each}

  <label class="row check" title={canRepeat ? "" : "Needs a measure to start on and an end condition"}>
    <span>Repeat</span>
    <span><input type="checkbox" bind:checked={repeat} disabled={!canRepeat} /> start again whenever the start condition holds after it ended</span>
  </label>
  {#if errors.repeat}<div class="err">{errors.repeat}</div>{/if}

  <details class="params">
    <summary>Intervention settings</summary>
    {#if meta.interventionCatalog[type]}<ParamFields type={meta.interventionCatalog[type]} bind:params {errors} />{/if}
    <label class="row">
      <span>Ramp (days)</span>
      <input type="number" min="0" max="365" step="1" bind:value={ramp} />
    </label>
    <label class="row">
      <span>Name (optional)</span>
      <input type="text" maxlength="120" bind:value={label} placeholder="e.g. Hospital trigger" />
    </label>
  </details>

  <p class="preview">{preview}</p>
  <div class="buttons">
    <button class="primary" onclick={submit} disabled={!sim.simId}>Add rule</button>
    <button onclick={onDone}>Cancel</button>
  </div>
</fieldset>

<style>
  .rule-form {
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 0.5rem 0.6rem;
    margin: 0 0 0.6rem;
    background: var(--panel);
  }
  .row {
    display: grid;
    grid-template-columns: 6.5rem 1fr;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.8rem;
    margin-bottom: 0.3rem;
  }
  .row.top {
    align-items: start;
  }
  .row.top > span:first-child {
    padding-top: 0.25rem;
  }
  .cond {
    min-width: 0; /* let the grid column shrink so the unit text stays inside the form */
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    align-items: flex-start;
  }
  .line {
    display: flex;
    gap: 0.3rem;
    align-items: center;
    width: 100%;
  }
  .line select {
    flex: 1;
    min-width: 0;
  }
  .line input[type="number"] {
    width: 4.5rem;
  }
  .unit {
    white-space: nowrap;
  }
  .check span:last-child {
    display: flex;
    gap: 0.3rem;
    align-items: center;
  }
  .hint,
  .muted {
    color: var(--muted);
    font-size: 0.75rem;
  }
  .hint {
    margin: -0.15rem 0 0.3rem 7rem;
  }
  .params summary {
    font-size: 0.78rem;
    cursor: pointer;
    margin: 0.2rem 0 0.3rem;
  }
  .params .row {
    grid-template-columns: 11rem 1fr;
  }
  .preview {
    font-size: 0.8rem;
    background: var(--panel-strong);
    border-left: 3px solid var(--accent);
    padding: 0.3rem 0.5rem;
    margin: 0.4rem 0;
  }
  .err {
    color: var(--danger);
    font-size: 0.75rem;
    margin: -0.15rem 0 0.25rem 7rem;
  }
  .buttons {
    display: flex;
    gap: 0.4rem;
  }
</style>
