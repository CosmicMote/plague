<script lang="ts">
  import { api, ApiError } from "../lib/api";
  import { camelToSnake, snakeToCamel } from "../lib/case";
  import { sim } from "../lib/stores/sim.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import type { Intervention, InterventionType, ParamSpec } from "../lib/types";

  type CardState = {
    scope: string; // "national" or state fips
    params: Record<string, number | string>;
    ramp: number;
    errors: Record<string, string>;
    busy: boolean;
  };

  const meta = $derived(sim.meta);
  const catalog = $derived(Object.entries(meta?.interventionCatalog ?? {}) as [string, InterventionType][]);

  function defaults(t: InterventionType): CardState {
    const params: Record<string, number | string> = {};
    for (const [k, p] of Object.entries(t.params)) params[k] = p.default;
    return { scope: "national", params, ramp: t.rampDays, errors: {}, busy: false };
  }

  let cards = $state<Record<string, CardState>>({});
  $effect(() => {
    for (const [key, t] of catalog) if (!cards[key]) cards[key] = defaults(t);
  });

  // In compare mode the panel acts on one run at a time (ui.interventionRun).
  const run = $derived(sim.b ? sim.run(ui.interventionRun) : sim.a);
  const other = $derived(sim.b ? sim.run(run.key === "a" ? "b" : "a") : null);
  const q = $derived(sim.runQuery(run.key));
  let applyBoth = $state(false);

  const active = $derived(run.interventions.filter((r) => r.endedTick === null));
  const history = $derived(run.interventions.filter((r) => r.endedTick !== null));
  const editing = $derived(ui.editingIntervention ? run.interventions.find((r) => r.id === ui.editingIntervention) : undefined);

  function runName(r: typeof run): string {
    return `${r.key.toUpperCase()} · ${r.label || `Run ${r.key.toUpperCase()}`}`;
  }

  function switchRun(key: "a" | "b") {
    if (key === ui.interventionRun) return;
    ui.editingIntervention = null;
    ui.interventionRun = key;
  }

  function availability(key: string): { ok: boolean; note: string } {
    const cm = run.scenario?.countermeasures;
    const day = key === "vaccination" ? cm?.vaccineAvailableDay : key === "treatment" ? cm?.treatmentAvailableDay : undefined;
    if (day === undefined) return { ok: true, note: "" };
    if (day === null) return { ok: false, note: "Not available in this scenario" };
    if (sim.day < day) return { ok: false, note: `Available on day ${day} (in ${day - sim.day} days)` };
    return { ok: true, note: `Available since day ${day}` };
  }

  function scopeString(s: string) {
    return s === "national" ? "national" : `state:${s}`;
  }

  function scopeLabel(scope: string) {
    if (scope === "national") return "National";
    return meta?.states.find((s) => `state:${s.fips}` === scope)?.name ?? scope;
  }

  function tracingWarning(scope: string): boolean {
    const sc = scopeString(scope);
    return !active.some((r) => r.type === "testing_isolation" && (r.scope === "national" || sc === "national" || r.scope === sc));
  }

  function fmtParam(spec: ParamSpec | undefined, v: number | string) {
    if (typeof v === "string" || !spec) return String(v);
    if (spec.unit === "fraction") return `${Math.round(v * 100)}%`;
    return `${v} ${spec.unit ?? ""}`.trim();
  }

  async function submit(key: string) {
    const card = cards[key];
    card.busy = true;
    card.errors = {};
    try {
      let rec: Intervention;
      if (editing && snakeToCamel(editing.type) === key) {
        rec = await api.patch<Intervention>(`/api/sim/interventions/${editing.id}${q}`, {
          scope: scopeString(card.scope),
          params: card.params,
          rampDays: card.ramp,
        });
        ui.editingIntervention = null;
      } else {
        const body = { type: camelToSnake(key), scope: scopeString(card.scope), params: card.params, rampDays: card.ramp };
        rec = await api.post<Intervention>(`/api/sim/interventions${q}`, body);
        if (other && applyBoth) {
          try {
            await api.post<Intervention>(`/api/sim/interventions${sim.runQuery(other.key)}`, body);
          } catch (e) {
            sim.toast(`Started in run ${run.key.toUpperCase()}, but not in run ${other.key.toUpperCase()}: ${e instanceof ApiError ? e.message : String(e)}`, "error", 8000);
          }
        }
      }
      const where = other ? (applyBoth && !editing ? " in both runs" : ` in run ${run.key.toUpperCase()}`) : "";
      sim.toast(`${catalog.find(([k]) => k === key)?.[1].label} (${scopeLabel(rec.scope)}) takes effect${where} on day ${rec.startedTick + 1} (next step).`);
      for (const w of rec.warnings) sim.toast(w, "warn");
    } catch (e) {
      if (e instanceof ApiError) {
        card.errors = e.fields;
        sim.toast(e.message, "error");
      } else sim.toast(String(e), "error");
    } finally {
      card.busy = false;
    }
  }

  async function end(r: Intervention) {
    try {
      await api.del(`/api/sim/interventions/${r.id}${q}`);
      sim.toast(`Ending ${r.type.replace("_", " ")} (${scopeLabel(r.scope)})${other ? ` in run ${run.key.toUpperCase()}` : ""}; it ramps down from day ${sim.day + 1}.`);
      if (ui.editingIntervention === r.id) ui.editingIntervention = null;
    } catch (e) {
      sim.toast(e instanceof ApiError ? e.message : String(e), "error");
    }
  }

  function edit(r: Intervention) {
    const key = snakeToCamel(r.type);
    cards[key] = {
      scope: r.scope === "national" ? "national" : r.scope.slice(6),
      params: { ...r.params },
      ramp: r.rampDays,
      errors: {},
      busy: false,
    };
    ui.editingIntervention = r.id;
    document.getElementById(`card-${key}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function cancelEdit() {
    const key = editing ? snakeToCamel(editing.type) : null;
    ui.editingIntervention = null;
    if (key) {
      const t = meta?.interventionCatalog[key];
      if (t) cards[key] = defaults(t);
    }
  }
</script>

<div class="panel">
  {#if sim.b}
    <div class="runpick">
      <div class="seg" role="radiogroup" aria-label="Run to act on">
        {#each sim.runs as r (r.key)}
          <button role="radio" aria-checked={run.key === r.key} class="run-{r.key}" class:on={run.key === r.key} onclick={() => switchRun(r.key)}>{runName(r)}</button>
        {/each}
      </div>
      <label class="both"><input type="checkbox" bind:checked={applyBoth} /> Start new interventions in both runs</label>
    </div>
  {/if}
  <section>
    <h3>Active interventions{sim.b ? ` in run ${run.key.toUpperCase()}` : ""} ({active.length})</h3>
    {#if active.length === 0}
      <p class="muted">None. Start one below; actions work while paused or running.</p>
    {:else}
      <ul class="list">
        {#each active as r (r.id)}
          {@const t = meta?.interventionCatalog[snakeToCamel(r.type)]}
          <li class:editing={ui.editingIntervention === r.id}>
            <div>
              <strong>{t?.label ?? r.type}</strong> · {scopeLabel(r.scope)} · from day {r.startedTick}
              <div class="params">
                {#each Object.entries(r.params) as [k, v] (k)}
                  <span>{t?.params[k]?.label ?? k}: {fmtParam(t?.params[k], v)}</span>
                {/each}
                <span>ramp {r.rampDays} d</span>
              </div>
              {#if r.type === "contact_tracing" && tracingWarning(r.scope === "national" ? "national" : r.scope.slice(6))}
                <div class="warn">⚠ No overlapping testing & isolation: tracing has no effect.</div>
              {/if}
            </div>
            <div class="actions">
              <button onclick={() => edit(r)}>Edit</button>
              <button class="danger" onclick={() => end(r)}>End</button>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
    {#if history.length}
      <details>
        <summary>History ({history.length})</summary>
        <ul class="list history">
          {#each history as r (r.id)}
            <li>
              {meta?.interventionCatalog[snakeToCamel(r.type)]?.label ?? r.type} · {scopeLabel(r.scope)} · days {r.startedTick}–{r.endedTick}
              {#if r.replaces}<span class="muted">(modified)</span>{/if}
            </li>
          {/each}
        </ul>
      </details>
    {/if}
  </section>

  <section>
    <h3>Start an intervention</h3>
    {#each catalog as [key, t] (key)}
      {@const card = cards[key]}
      {@const avail = availability(key)}
      {@const isEditing = editing && snakeToCamel(editing.type) === key}
      {#if card}
        <article class="card" id="card-{key}" class:editing={isEditing}>
          <header>
            <h4>{t.label}</h4>
            {#if avail.note}<span class="avail" class:no={!avail.ok}>{avail.note}</span>{/if}
          </header>
          <p class="desc">{t.description}</p>
          <fieldset disabled={!avail.ok || card.busy}>
            <label class="row">
              <span>Scope</span>
              <select bind:value={card.scope}>
                <option value="national">National</option>
                {#each meta?.states ?? [] as st (st.fips)}
                  <option value={st.fips}>{st.name}</option>
                {/each}
              </select>
            </label>
            {#each Object.entries(t.params) as [pk, p] (pk)}
              <label class="row">
                <span>{p.label ?? pk}{p.unit && p.unit !== "fraction" ? ` (${p.unit})` : ""}</span>
                {#if p.kind === "enum"}
                  <select bind:value={card.params[pk]}>
                    {#each p.options ?? [] as o (o)}<option value={o}>{o}</option>{/each}
                  </select>
                {:else}
                  <span class="slider">
                    <input type="range" min={p.min} max={p.max} step={p.step ?? 0.01} bind:value={card.params[pk]} aria-label={p.label ?? pk} />
                    <input type="number" min={p.min} max={p.max} step={p.step ?? 0.01} bind:value={card.params[pk]} aria-label="{p.label ?? pk} value" />
                    {#if p.unit === "fraction"}<span class="muted pct">{Math.round(Number(card.params[pk]) * 100)}%</span>{/if}
                  </span>
                {/if}
              </label>
              {#if card.errors[`params.${pk}`]}<div class="err">{card.errors[`params.${pk}`]}</div>{/if}
            {/each}
            <details class="adv">
              <summary>Advanced</summary>
              <label class="row">
                <span>Ramp (days)</span>
                <input type="number" min="0" max="365" step="1" bind:value={card.ramp} />
              </label>
              {#if card.errors.rampDays}<div class="err">{card.errors.rampDays}</div>{/if}
            </details>
            {#if key === "contactTracing" && tracingWarning(card.scope)}
              <div class="warn">⚠ Requires testing & isolation in an overlapping scope; otherwise no effect.</div>
            {/if}
            <div class="buttons">
              <button class="primary" onclick={() => submit(key)} disabled={!sim.simId}>{isEditing ? "Save changes" : "Start"}</button>
              {#if isEditing}<button onclick={cancelEdit}>Cancel edit</button>{/if}
            </div>
          </fieldset>
        </article>
      {/if}
    {/each}
  </section>
</div>

<style>
  .runpick {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    padding-bottom: 0.5rem;
    margin-bottom: 0.5rem;
    border-bottom: 1px solid var(--border);
  }
  .runpick .seg {
    display: flex;
  }
  .runpick .seg button {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    border-radius: 0;
    border-width: 1.5px;
  }
  .runpick .seg button:first-child {
    border-radius: 4px 0 0 4px;
  }
  .runpick .seg button:last-child {
    border-radius: 0 4px 4px 0;
    margin-left: -1px;
  }
  .runpick .run-a.on {
    border-color: var(--run-a);
    box-shadow: inset 0 -3px 0 var(--run-a);
    font-weight: 600;
  }
  .runpick .run-b.on {
    border-color: var(--run-b);
    box-shadow: inset 0 -3px 0 var(--run-b);
    font-weight: 600;
  }
  .both {
    font-size: 0.8rem;
  }
  .panel {
    padding: 0.25rem 0.6rem;
  }
  h3 {
    font-size: 0.95rem;
    margin: 0.5rem 0;
  }
  h4 {
    margin: 0;
    font-size: 0.9rem;
  }
  .list {
    list-style: none;
    padding: 0;
    margin: 0 0 0.5rem;
  }
  .list li {
    display: flex;
    justify-content: space-between;
    gap: 0.5rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.35rem 0.5rem;
    margin-bottom: 0.3rem;
    font-size: 0.82rem;
  }
  .list li.editing,
  .card.editing {
    outline: 2px solid var(--accent);
  }
  .history li {
    display: block;
  }
  .params {
    display: flex;
    gap: 0.6rem;
    flex-wrap: wrap;
    color: var(--muted);
    font-size: 0.75rem;
  }
  .actions {
    display: flex;
    gap: 0.3rem;
    align-items: flex-start;
  }
  .card {
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 0.5rem 0.6rem;
    margin-bottom: 0.6rem;
    background: var(--panel);
  }
  .card header {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
  }
  .desc {
    font-size: 0.78rem;
    color: var(--muted);
    margin: 0.2rem 0 0.4rem;
  }
  fieldset {
    border: none;
    padding: 0;
    margin: 0;
  }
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
  .avail {
    font-size: 0.75rem;
    color: var(--ok-fg);
  }
  .avail.no {
    color: var(--muted);
  }
  .warn {
    color: var(--warn-fg);
    background: var(--warn-bg);
    padding: 0.2rem 0.4rem;
    border-radius: 3px;
    font-size: 0.75rem;
    margin: 0.2rem 0;
  }
  .err {
    color: var(--danger);
    font-size: 0.75rem;
    margin: -0.15rem 0 0.25rem 11.5rem;
  }
  .buttons {
    display: flex;
    gap: 0.4rem;
    margin-top: 0.3rem;
  }
  .adv summary {
    font-size: 0.78rem;
    cursor: pointer;
    margin: 0.2rem 0;
  }
  .muted {
    color: var(--muted);
  }
  fieldset:disabled {
    opacity: 0.55;
  }
</style>
