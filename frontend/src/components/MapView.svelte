<script lang="ts">
  import { Deck, OrthographicView, type PickingInfo } from "@deck.gl/core";
  import { GeoJsonLayer, TextLayer } from "@deck.gl/layers";
  import { onDestroy, onMount } from "svelte";
  import { autoMax, colorFor, MAP_PALETTE, rampForMetric } from "../lib/colors";
  import { snakeToCamel } from "../lib/case";
  import { fmtInt, fmtNum, fmtPct } from "../lib/format";
  import { sim } from "../lib/stores/sim.svelte";
  import { theme } from "../lib/stores/theme.svelte";
  import { ui } from "../lib/stores/ui.svelte";
  import MapLegend from "./MapLegend.svelte";

  type Feature = {
    id: string;
    properties: { index: number; name?: string; STUSPS?: string };
    geometry: unknown;
  };
  type FC = { type: "FeatureCollection"; features: Feature[] };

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

  function metricSlice(): Float32Array | null {
    const m = sim.metrics;
    if (!m || !nCounties || metricIdx < 0) return null;
    return m.subarray(metricIdx * nCounties, (metricIdx + 1) * nCounties);
  }

  const range = $derived.by(() => {
    void sim.metricsVersion;
    if (ui.rangeMode === "fixed") return info?.fixedMax ?? 1;
    const vals = metricSlice();
    return Math.max(ui.metric === "immune_fraction" ? 0.01 : 1, autoMax(vals));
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
    const max = range;
    const scale = ui.scale;
    const borderAlpha = zoom > baseZoom + 1.5 ? 110 : zoom > baseZoom + 0.6 ? 50 : 0;
    const selIdx = selectedCountyIndex();
    const selState = sim.selectionScope.startsWith("state:") ? sim.selectionScope.slice(6) : null;
    const seed = sim.seedCounty;
    const pal = MAP_PALETTE[theme.current];
    const ramp = rampForMetric(ui.metric);
    const layers: unknown[] = [
      new GeoJsonLayer({
        id: "counties",
        data: counties as never,
        filled: true,
        stroked: borderAlpha > 0,
        getFillColor: ((f: Feature) => colorFor(vals ? vals[f.properties.index] : 0, max, scale, ramp, pal.zero)) as never,
        getLineColor: [...pal.countyLine, borderAlpha],
        lineWidthUnits: "pixels",
        getLineWidth: 0.5,
        pickable: true,
        autoHighlight: true,
        highlightColor: [255, 255, 255, 140],
        updateTriggers: { getFillColor: [sim.metricsVersion, ui.metric, scale, max, theme.current], getLineColor: [theme.current, borderAlpha] },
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
      if (sim.day === 0 && meta) {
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
      hover = null;
      ui.hoveredCounty = null;
    }
  }

  export function resetView() {
    if (!deck || !counties) return;
    fit = computeFit(counties);
    baseZoom = fit.zoom;
    deck.setProps({ initialViewState: { ...fit, transitionDuration: 300 } });
    zoom = fit.zoom;
  }

  onMount(async () => {
    try {
      const [c, s] = await Promise.all([
        fetch("/api/geo/counties.geojson").then((r) => r.json()),
        fetch("/api/geo/states.geojson").then((r) => r.json()),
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
      initialViewState: fit,
      controller: { doubleClickZoom: true, scrollZoom: { smooth: false, speed: 0.02 } },
      onViewStateChange: ({ viewState }) => {
        zoom = (viewState as { zoom: number }).zoom;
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
    void [sim.metricsVersion, ui.metric, ui.scale, range, sim.selectionScope, sim.seedCounty, sim.day, zoom, theme.current];
    deck?.setProps({ layers: buildLayers() as never });
  });

  const hoverInfo = $derived.by(() => {
    void sim.metricsVersion;
    if (!hover || !meta) return null;
    const c = meta.counties[hover.index];
    const m = sim.metrics;
    const n = nCounties;
    const vals = m ? meta.metricNames.map((_, k) => m[k * n + hover!.index]) : null;
    const st = meta.states.find((s) => s.fips === c.stateFips);
    return { c, st, vals };
  });
</script>

<div class="map-wrap">
  <div class="map" bind:this={container} role="application" aria-label="County map. Click a county to select it, shift-click for its state, click empty space for national."></div>
  {#if loadError}<div class="error">{loadError}</div>{/if}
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
      <button class:on={ui.rangeMode === "auto"} onclick={() => (ui.rangeMode = "auto")} title="Range from the current 99th percentile">Auto</button>
      <button class:on={ui.rangeMode === "fixed"} onclick={() => (ui.rangeMode = "fixed")} title="Fixed range per metric">Fixed</button>
    </div>
    <button onclick={resetView}>Reset view</button>
  </div>
  {#if info}
    <div class="legend-pos"><MapLegend label={info.label} unit={info.unit} max={range} scale={ui.scale} ramp={rampForMetric(ui.metric)} /></div>
  {/if}
  {#if hoverInfo}
    <div class="tooltip" style:left="{hover!.x + 14}px" style:top="{hover!.y + 14}px">
      <div class="t-title">{hoverInfo.c.name}, {hoverInfo.c.stateAbbr}</div>
      <div>Population {fmtInt(hoverInfo.c.population)}</div>
      {#if hoverInfo.vals && meta}
        {#each meta.metricNames as m, k (m)}
          {@const mi = meta.metricInfo[snakeToCamel(m)]}
          <div class="t-row"><span>{mi.label}</span><span>{mi.unit === "fraction" ? fmtPct(hoverInfo.vals[k], 1) : fmtNum(hoverInfo.vals[k])}</span></div>
        {/each}
      {/if}
    </div>
  {/if}
  <p class="toy">Toy model with illustrative parameters; not a forecast.</p>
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
  .t-title {
    font-weight: 600;
  }
  .t-row {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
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
