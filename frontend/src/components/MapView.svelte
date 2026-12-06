<script lang="ts">
  import { Deck, OrthographicView, type PickingInfo } from "@deck.gl/core";
  import { GeoJsonLayer, TextLayer } from "@deck.gl/layers";
  import { onDestroy, onMount, type Snippet } from "svelte";
  import { autoMax, colorFor, deltaColorFor, DIVERGING, higherIsBetter, MAP_PALETTE, rampForMetric } from "../lib/colors";
  import { appUrl } from "../lib/api";
  import { deltaWorse } from "../lib/compare";
  import { snakeToCamel } from "../lib/case";
  import { fmtInt, fmtNum, fmtPct } from "../lib/format";
  import { sim, type RunState } from "../lib/stores/sim.svelte";
  import { theme } from "../lib/stores/theme.svelte";
  import { timeline } from "../lib/stores/timeline.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import MapLegend from "./MapLegend.svelte";

  type Feature = {
    id: string;
    properties: { index: number; name?: string; STUSPS?: string };
    geometry: unknown;
  };
  type FC = { type: "FeatureCollection"; features: Feature[] };

  interface Props {
    /** Which data to draw: run A, run B, or the Δ (how much worse B is than A). */
    show?: "a" | "b" | "delta";
    /** Identifies this map for pan/zoom linking. */
    id?: string;
    controls?: boolean;
    legend?: boolean;
    /** Label chip in the corner (compare mode). */
    title?: string | null;
    /** Extra buttons appended to the controls bar. */
    toolbar?: Snippet;
  }
  let { show = "a", id = "main", controls = true, legend = true, title = null, toolbar }: Props = $props();

  let container: HTMLDivElement;
  let deck: Deck<OrthographicView> | null = null;
  let counties = $state.raw<FC | null>(null);
  let statesFc = $state.raw<FC | null>(null);
  let loadError = $state<string | null>(null);
  let fit: { target: [number, number, number]; zoom: number } | null = null;
  let zoom = $state(0);
  let baseZoom = 0;
  let hover = $state<{ x: number; y: number; index: number } | null>(null);

  const meta = $derived(sim.meta);
  const metricIdx = $derived(meta ? meta.metricNames.indexOf(ui.metric) : 0);
  const info = $derived(meta?.metricInfo[snakeToCamel(ui.metric)]);
  const nCounties = $derived(meta?.counties.length ?? 0);

  const runOf = (key: "a" | "b"): RunState => (key === "b" && sim.b ? sim.b : sim.a);
  const dataRun = $derived(runOf(show === "b" ? "b" : "a"));

  /** The map shows the live frame, or the timeline's day (see stores/timeline.svelte.ts). */
  const shownDay = $derived(timeline.day ?? sim.day);

  function metricSlice(r: RunState = dataRun): Float32Array | null {
    const m = timeline.metrics(r);
    if (!m || !nCounties || metricIdx < 0) return null;
    return m.subarray(metricIdx * nCounties, (metricIdx + 1) * nCounties);
  }

  // Δ map: per-county "how much worse is B", recomputed when either run's metrics change.
  const delta = $derived.by(() => {
    void sim.a.metricsVersion;
    void sim.b?.metricsVersion;
    void timeline.version;
    void timeline.day;
    if (show !== "delta" || !sim.b) return null;
    const a = metricSlice(sim.a);
    const b = metricSlice(sim.b);
    return a && b ? deltaWorse(a, b, higherIsBetter(ui.metric)) : null;
  });

  // In compare mode the A and B maps share one range, so equal colours mean equal values.
  const range = $derived.by(() => {
    void sim.a.metricsVersion;
    void sim.b?.metricsVersion;
    void timeline.version;
    void timeline.day;
    const floor = ui.metric === "immune_fraction" ? 0.01 : 1;
    if (show === "delta") {
      if (ui.rangeMode === "fixed") return info?.fixedMax ?? 1;
      return Math.max(ui.metric === "immune_fraction" ? 0.005 : 0.5, autoMax(delta?.abs ?? null));
    }
    if (ui.rangeMode === "fixed") return info?.fixedMax ?? 1;
    const runs = sim.b ? [sim.a, sim.b] : [dataRun];
    // Replaying: hold the range at the run's peak, so colours compare across days (a quiet early
    // day must not look as intense as the peak). Per-frame auto until the peaks have loaded.
    const peaks = timeline.day === null ? [] : runs.map((r) => timeline.peaks[r.key]?.[ui.metric]);
    if (peaks.length && peaks.every((p) => p !== undefined)) return Math.max(floor, ...(peaks as number[]));
    return Math.max(floor, ...runs.map((r) => autoMax(metricSlice(r))));
  });

  function computeFit(fc: FC): { target: [number, number, number]; zoom: number } {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const visit = (c: unknown): void => {
      if (Array.isArray(c) && typeof c[0] === "number") {
        const [x, y] = c as number[];
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      } else if (Array.isArray(c)) c.forEach(visit);
    };
    for (const f of fc.features) visit((f.geometry as { coordinates: unknown }).coordinates);
    const w = container.clientWidth || 800;
    const h = container.clientHeight || 500;
    const z = Math.log2(Math.min(w / (maxX - minX), h / (maxY - minY)) * 0.92);
    return { target: [(minX + maxX) / 2, (minY + maxY) / 2, 0], zoom: z };
  }

  function selectedCountyIndex(): number | null {
    if (!sim.selectionScope.startsWith("county:") || !meta) return null;
    const fips = sim.selectionScope.slice(7);
    return meta.counties.find((c) => c.fips === fips)?.index ?? null;
  }

  function buildLayers() {
    if (!counties || !statesFc) return [];
    const vals = metricSlice();
    const d = delta;
    const max = range;
    const scale = ui.scale;
    const borderAlpha = zoom > baseZoom + 1.5 ? 110 : zoom > baseZoom + 0.6 ? 50 : 0;
    const selIdx = selectedCountyIndex();
    const selState = sim.selectionScope.startsWith("state:") ? sim.selectionScope.slice(6) : null;
    const seed = dataRun.seedCounty;
    const pal = MAP_PALETTE[theme.current];
    const ramp = rampForMetric(ui.metric);
    const div = DIVERGING[theme.current];
    const fill =
      show === "delta"
        ? (f: Feature) => (d ? deltaColorFor(d.worse[f.properties.index], d.bothZero[f.properties.index] === 1, max, scale, div, pal.zero) : pal.zero)
        : (f: Feature) => colorFor(vals ? vals[f.properties.index] : 0, max, scale, ramp, pal.zero);
    const layers: unknown[] = [
      new GeoJsonLayer({
        id: "counties",
        data: counties as never,
        filled: true,
        stroked: borderAlpha > 0,
        getFillColor: fill as never,
        getLineColor: [...pal.countyLine, borderAlpha],
        lineWidthUnits: "pixels",
        getLineWidth: 0.5,
        pickable: true,
        autoHighlight: true,
        highlightColor: [255, 255, 255, 140],
        updateTriggers: {
          getFillColor: [dataRun.metricsVersion, sim.b?.metricsVersion, timeline.version, timeline.day, show, ui.metric, scale, max, theme.current],
          getLineColor: [theme.current, borderAlpha],
        },
      }),
      new GeoJsonLayer({
        id: "states",
        data: statesFc as never,
        filled: false,
        stroked: true,
        getLineColor: pal.stateLine,
        updateTriggers: { getLineColor: theme.current },
        lineWidthUnits: "pixels",
        getLineWidth: 1,
      }),
    ];
    if (selState) {
      layers.push(
        new GeoJsonLayer({
          id: "selected-state",
          data: { type: "FeatureCollection", features: statesFc.features.filter((f) => f.id === selState) } as never,
          filled: false,
          stroked: true,
          getLineColor: pal.selected,
          lineWidthUnits: "pixels",
          getLineWidth: 3,
        }),
      );
    }
    if (seed) {
      layers.push(
        new GeoJsonLayer({
          id: "seed-county",
          data: { type: "FeatureCollection", features: [counties.features[seed.index]] } as never,
          filled: false,
          stroked: true,
          getLineColor: pal.seed,
          lineWidthUnits: "pixels",
          getLineWidth: 2.5,
        }),
      );
      if (shownDay === 0 && meta) {
        const c = meta.counties[seed.index];
        layers.push(
          new TextLayer({
            id: "seed-label",
            data: [{ position: c.centroid, text: `Seed: ${seed.name}, ${seed.state}` }],
            getPosition: (d: { position: [number, number] }) => d.position,
            getText: (d: { text: string }) => d.text,
            getSize: 14,
            getColor: pal.labelFg,
            getPixelOffset: [0, -18],
            background: true,
            getBackgroundColor: pal.labelBg,
            backgroundPadding: [4, 2],
            fontFamily: "system-ui, sans-serif",
          }),
        );
      }
    }
    if (selIdx !== null) {
      layers.push(
        new GeoJsonLayer({
          id: "selected-county",
          data: { type: "FeatureCollection", features: [counties.features[selIdx]] } as never,
          filled: false,
          stroked: true,
          getLineColor: pal.selected,
          lineWidthUnits: "pixels",
          getLineWidth: 3,
        }),
      );
    }
    // Compare mode: outline the county hovered on either map, so the maps can be read together.
    const hov = ui.hoveredCounty;
    if (sim.b && hov !== null && counties.features[hov]) {
      layers.push(
        new GeoJsonLayer({
          id: "hovered-county",
          data: { type: "FeatureCollection", features: [counties.features[hov]] } as never,
          filled: false,
          stroked: true,
          getLineColor: pal.selected,
          lineWidthUnits: "pixels",
          getLineWidth: 2,
        }),
      );
    }
    return layers;
  }

  function onClick(info: PickingInfo, event: { srcEvent?: MouseEvent }) {
    const f = info.object as Feature | undefined;
    if (!f || !meta) {
      sim.select("national");
      return;
    }
    const c = meta.counties[f.properties.index];
    if (event.srcEvent?.shiftKey) sim.select(`state:${c.stateFips}`);
    else sim.select(`county:${c.fips}`);
  }

  function onHover(info: PickingInfo) {
    const f = info.object as Feature | undefined;
    if (f) {
      hover = { x: info.x, y: info.y, index: f.properties.index };
      ui.hoveredCounty = f.properties.index;
    } else {
      if (hover) ui.hoveredCounty = null;
      hover = null;
    }
  }

  export function resetView() {
    if (!deck || !counties) return;
    fit = computeFit(counties);
    baseZoom = fit.zoom;
    deck.setProps({ initialViewState: { ...fit, transitionDuration: 300 } });
    zoom = fit.zoom;
    if (sim.b) ui.linkedView = { view: { target: fit.target, zoom: fit.zoom }, source: id };
  }

  // Linked maps: follow pan/zoom made on the other map.
  $effect(() => {
    const lv = ui.linkedView;
    if (!deck || !lv || lv.source === id || !sim.b) return;
    deck.setProps({ initialViewState: { ...lv.view } });
    zoom = lv.view.zoom;
  });

  onMount(async () => {
    try {
      const [c, s] = await Promise.all([
        fetch(appUrl("/api/geo/counties.geojson")).then((r) => r.json()),
        fetch(appUrl("/api/geo/states.geojson")).then((r) => r.json()),
      ]);
      counties = c;
      statesFc = s;
    } catch (e) {
      loadError = `Could not load map geometry: ${(e as Error).message}`;
      return;
    }
    fit = computeFit(counties!);
    baseZoom = fit.zoom;
    zoom = fit.zoom;
    deck = new Deck({
      parent: container,
      views: new OrthographicView({ id: "map", flipY: false }),
      // A map opened mid-comparison starts where the other map is.
      initialViewState: sim.b && ui.linkedView ? { ...ui.linkedView.view } : fit,
      controller: { doubleClickZoom: true, scrollZoom: { smooth: false, speed: 0.02 } },
      onViewStateChange: ({ viewState, interactionState }) => {
        const vs = viewState as { zoom: number; target: [number, number, number] };
        zoom = vs.zoom;
        const moving = interactionState && (interactionState.isDragging || interactionState.isPanning || interactionState.isZooming || interactionState.inTransition);
        if (sim.b && moving) ui.linkedView = { view: { target: [...vs.target] as [number, number, number], zoom: vs.zoom }, source: id };
      },
      onClick,
      onHover,
      getCursor: ({ isHovering, isDragging }) => (isDragging ? "grabbing" : isHovering ? "pointer" : "grab"),
      layers: buildLayers() as never,
    });
  });

  onDestroy(() => deck?.finalize());

  $effect(() => {
    // Re-render on any input change (metrics, metric, scale, range, selection, zoom band).
    void [dataRun.metricsVersion, sim.b?.metricsVersion, timeline.version, timeline.day, delta, show, ui.metric, ui.scale, range, sim.selectionScope, dataRun.seedCounty, shownDay, zoom, theme.current, sim.b ? ui.hoveredCounty : null];
    deck?.setProps({ layers: buildLayers() as never });
  });

  const hoverInfo = $derived.by(() => {
    void sim.a.metricsVersion;
    void sim.b?.metricsVersion;
    void timeline.version;
    void timeline.day;
    if (!hover || !meta) return null;
    const c = meta.counties[hover.index];
    const n = nCounties;
    const read = (r: RunState) => {
      const m = timeline.metrics(r);
      return m ? meta.metricNames.map((_, k) => m[k * n + hover!.index]) : null;
    };
    const vals = read(dataRun);
    const valsB = sim.b ? read(sim.b) : null;
    const valsA = sim.b ? read(sim.a) : null;
    const st = meta.states.find((s) => s.fips === c.stateFips);
    return { c, st, vals, valsA, valsB };
  });

  // Keep the tooltip inside the map: flip it left of the cursor near the right edge.
  const tipLeft = $derived.by(() => {
    if (!hover) return 0;
    const w = hoverInfo?.valsB ? 310 : 230;
    return hover.x + 14 + w > (container?.clientWidth ?? Infinity) ? Math.max(4, hover.x - 14 - w) : hover.x + 14;
  });

  function fmtMetric(unit: string, v: number | undefined | null): string {
    return unit === "fraction" ? fmtPct(v ?? null, 1) : fmtNum(v ?? null);
  }
</script>

<div class="map-wrap">
  <div class="map" bind:this={container} role="application" aria-label="County map. Click a county to select it, shift-click for its state, click empty space for national."></div>
  {#if loadError}<div class="error">{loadError}</div>{/if}
  {#if title}<div class="title-chip run-{show}">{title}</div>{/if}
  {#if controls}
  <div class="controls">
    <label>
      Metric
      <select bind:value={ui.metric}>
        {#each meta?.metricNames ?? [] as m (m)}
          <option value={m}>{meta?.metricInfo[snakeToCamel(m)]?.label ?? m}</option>
        {/each}
      </select>
    </label>
    <div class="seg" role="group" aria-label="Color scale">
      <button class:on={ui.scale === "linear"} onclick={() => (ui.scale = "linear")}>Linear</button>
      <button class:on={ui.scale === "log"} onclick={() => (ui.scale = "log")}>Log</button>
    </div>
    <div class="seg" role="group" aria-label="Color range">
      <button class:on={ui.rangeMode === "auto"} onclick={() => (ui.rangeMode = "auto")} title="Range from the current 99th percentile (while replaying: the run's peak, so days compare)">Auto</button>
      <button class:on={ui.rangeMode === "fixed"} onclick={() => (ui.rangeMode = "fixed")} title="Fixed range per metric">Fixed</button>
    </div>
    <button onclick={resetView}>Reset view</button>
    {#if toolbar}{@render toolbar()}{/if}
  </div>
  {/if}
  {#if info && legend}
    <div class="legend-pos">
      {#if show === "delta"}
        <MapLegend label={`Δ ${info.label}`} unit={info.unit} max={range} scale={ui.scale} ramp={DIVERGING[theme.current]} diverging />
      {:else}
        <MapLegend label={info.label} unit={info.unit} max={range} scale={ui.scale} ramp={rampForMetric(ui.metric)} />
      {/if}
    </div>
  {/if}
  {#if hoverInfo}
    <div class="tooltip" class:wide={!!hoverInfo.valsB} style:left="{tipLeft}px" style:top="{hover!.y + 14}px">
      <div class="t-title">{hoverInfo.c.name}, {hoverInfo.c.stateAbbr}{#if timeline.day !== null}<span class="t-day"> · day {timeline.day}</span>{/if}</div>
      <div>Population {fmtInt(hoverInfo.c.population)}</div>
      {#if hoverInfo.valsA && hoverInfo.valsB && meta}
        <div class="t-row t-head"><span></span><span class="ca">A</span><span class="cb">B</span></div>
        {#each meta.metricNames as m, k (m)}
          {@const mi = meta.metricInfo[snakeToCamel(m)]}
          <div class="t-row" class:cur={m === ui.metric}><span>{mi.label}</span><span>{fmtMetric(mi.unit, hoverInfo.valsA[k])}</span><span>{fmtMetric(mi.unit, hoverInfo.valsB[k])}</span></div>
        {/each}
      {:else if hoverInfo.vals && meta}
        {#each meta.metricNames as m, k (m)}
          {@const mi = meta.metricInfo[snakeToCamel(m)]}
          <div class="t-row"><span>{mi.label}</span><span>{fmtMetric(mi.unit, hoverInfo.vals[k])}</span></div>
        {/each}
      {/if}
    </div>
  {/if}
  {#if legend}<p class="toy">Toy model with illustrative parameters; not a forecast.</p>{/if}
</div>

<style>
  .map-wrap {
    position: relative;
    height: 100%;
    min-height: 300px;
    background: var(--map-bg);
    overflow: hidden;
  }
  .map {
    position: absolute;
    inset: 0;
  }
  .controls {
    position: absolute;
    top: 0.5rem;
    left: 0.5rem;
    z-index: 3;
    max-width: calc(100% - 1rem);
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    align-items: center;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.3rem 0.4rem;
    font-size: 0.8rem;
  }
  .seg {
    display: inline-flex;
  }
  .seg button {
    border-radius: 0;
  }
  .seg button:first-child {
    border-radius: 3px 0 0 3px;
  }
  .seg button:last-child {
    border-radius: 0 3px 3px 0;
    margin-left: -1px;
  }
  .seg button.on {
    background: var(--accent);
    color: var(--on-accent);
    border-color: var(--accent);
  }
  .legend-pos {
    position: absolute;
    left: 0.5rem;
    bottom: 1.6rem;
  }
  .tooltip {
    position: absolute;
    pointer-events: none;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.35rem 0.5rem;
    font-size: 0.75rem;
    min-width: 220px;
    box-shadow: 0 2px 6px var(--shadow);
    z-index: 5;
  }
  .tooltip.wide {
    min-width: 300px;
  }
  .t-title {
    font-weight: 600;
  }
  .t-day {
    font-weight: normal;
    color: var(--muted);
  }
  .t-row {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
  }
  .t-row span:not(:first-child) {
    min-width: 3.5rem;
    text-align: right;
  }
  .t-row span:first-child {
    flex: 1;
  }
  .t-row.cur {
    font-weight: 600;
  }
  .t-head {
    font-weight: 600;
  }
  .ca {
    color: var(--run-a);
  }
  .cb {
    color: var(--run-b);
  }
  .title-chip {
    position: absolute;
    bottom: 1.4rem;
    right: 0.5rem;
    z-index: 2;
    max-width: 45%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    background: var(--panel-strong);
    border: 2px solid var(--border);
    border-radius: 999px;
    padding: 0.15rem 0.6rem;
    font-size: 0.8rem;
    font-weight: 600;
  }
  .title-chip.run-a {
    border-color: var(--run-a);
    color: var(--run-a);
  }
  .title-chip.run-b {
    border-color: var(--run-b);
    color: var(--run-b);
  }
  .toy {
    position: absolute;
    right: 0.5rem;
    bottom: 0.2rem;
    margin: 0;
    font-size: 0.7rem;
    color: var(--muted);
  }
  .error {
    position: absolute;
    top: 3rem;
    left: 0.5rem;
    color: var(--danger);
  }
</style>
