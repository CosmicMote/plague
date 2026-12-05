<script lang="ts">
  import { onDestroy, onMount, type Snippet } from "svelte";
  import uPlot from "uplot";
  import InfoTip, { type Term } from "../InfoTip.svelte";
  import { theme } from "../../lib/stores/theme.svelte";

  // Canvas colours uPlot can't take from CSS.
  const AXIS_COLORS = {
    light: { text: "#1c2430", grid: "rgba(0,0,0,0.07)" },
    dark: { text: "#c9d1db", grid: "rgba(255,255,255,0.09)" },
  };

  export interface Marker {
    day: number;
    label: string;
    kind: "start" | "end";
    color?: string; // overrides the default start/end colour (compare mode tags runs)
  }

  interface Props {
    title: string;
    data: uPlot.AlignedData;
    series: uPlot.Series[];
    scales?: uPlot.Scales;
    axes?: uPlot.Axis[];
    bands?: uPlot.Band[]; // fills between series pairs (stacked areas); fixed per configKey
    markers?: Marker[];
    refLine?: number | null;
    height?: number;
    configKey?: string; // change to rebuild the chart (series/scales changed)
    info?: Term[]; // glossary shown from an ⓘ icon next to the title
    controls?: Snippet; // small controls shown on the title line, right-aligned
  }

  let {
    title,
    data,
    series,
    scales = {},
    axes,
    bands,
    markers = [],
    refLine = null,
    height = 170,
    configKey = "",
    info = [],
    controls,
  }: Props = $props();

  let el: HTMLDivElement;
  let tip = $state<{ x: number; text: string } | null>(null);
  let chart: uPlot | null = null;
  let ro: ResizeObserver | null = null;
  let builtKey = "";
  let markersRef: Marker[] = [];
  let refLineRef: number | null = null;

  function markerPlugin(): uPlot.Plugin {
    return {
      hooks: {
        draw: [
          (u: uPlot) => {
            const ctx = u.ctx;
            const { top, height: h } = u.bbox;
            ctx.save();
            if (refLineRef !== null) {
              const y = u.valToPos(refLineRef, "y", true);
              if (y >= top && y <= top + h) {
                ctx.strokeStyle = "rgba(120,120,120,0.9)";
                ctx.setLineDash([4, 4]);
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(u.bbox.left, y);
                ctx.lineTo(u.bbox.left + u.bbox.width, y);
                ctx.stroke();
              }
            }
            for (const m of markersRef) {
              const x = u.valToPos(m.day, "x", true);
              if (x < u.bbox.left || x > u.bbox.left + u.bbox.width) continue;
              ctx.strokeStyle = m.color ?? (m.kind === "start" ? "rgba(214,39,40,0.75)" : "rgba(31,119,180,0.75)");
              ctx.setLineDash(m.kind === "start" ? [] : [3, 3]);
              ctx.lineWidth = 1.5;
              ctx.beginPath();
              ctx.moveTo(x, top);
              ctx.lineTo(x, top + h);
              ctx.stroke();
            }
            ctx.restore();
          },
        ],
        setCursor: [
          (u: uPlot) => {
            const left = u.cursor.left ?? -1;
            if (left < 0) {
              tip = null;
              return;
            }
            const near = markersRef.filter((m) => Math.abs(u.valToPos(m.day, "x") - left) < 6);
            tip = near.length ? { x: left, text: near.map((m) => m.label).join("\n") } : null;
          },
        ],
      },
    };
  }

  function build() {
    chart?.destroy();
    const width = Math.max(200, el.clientWidth);
    const ac = AXIS_COLORS[theme.current];
    const opts: uPlot.Options = {
      width,
      height,
      series,
      // uPlot mutates band objects, so give it copies.
      bands: bands?.map((b) => ({ ...b })),
      scales: { x: { time: false }, ...scales },
      // Value axes (index > 0) get compact labels (e.g. "400k") unless the caller
      // supplies its own formatter; uPlot's default "400,000" overflows the gutter.
      axes: (axes ?? [{ label: "day", size: 30, labelSize: 14 }, { size: 56 }]).map((a, i) => ({
        ...a,
        stroke: a.stroke ?? ac.text,
        grid: { stroke: ac.grid, ...a.grid },
        ticks: { stroke: ac.grid, ...a.ticks },
        ...(i > 0 && !a.values ? { values: (_u: uPlot, vals: number[]) => vals.map((v) => fmtAxis(v)) } : {}),
      })),
      legend: { live: true },
      cursor: { drag: { x: true, y: false } },
      plugins: [markerPlugin()],
    };
    chart = new uPlot(opts, data, el);
    builtKey = `${configKey}|${theme.current}`;
  }

  function fmtAxis(v: number | null): string {
    if (v === null) return "";
    const a = Math.abs(v);
    if (a >= 1e9) return `${+(v / 1e9).toFixed(1)}B`;
    if (a >= 1e6) return `${+(v / 1e6).toFixed(1)}M`;
    if (a >= 1e3) return `${+(v / 1e3).toFixed(1)}k`;
    return `${+v.toPrecision(3)}`;
  }

  onMount(() => {
    build();
    ro = new ResizeObserver(() => chart?.setSize({ width: Math.max(200, el.clientWidth), height }));
    ro.observe(el);
  });

  onDestroy(() => {
    ro?.disconnect();
    chart?.destroy();
  });

  $effect(() => {
    markersRef = markers;
    refLineRef = refLine;
    if (!chart) return;
    if (`${configKey}|${theme.current}` !== builtKey) build();
    else chart.setData(data);
  });
</script>

<figure class="chart">
  <figcaption>
    <span>{title}{#if info.length}<InfoTip terms={info} label={`Definitions for ${title}`} />{/if}</span>
    {#if controls}{@render controls()}{/if}
  </figcaption>
  <div class="plot" bind:this={el}></div>
  {#if tip}
    <div class="tip" style:left="{tip.x + 60}px">{tip.text}</div>
  {/if}
</figure>

<style>
  .chart {
    margin: 0 0 0.75rem;
    position: relative;
  }
  figcaption {
    font-weight: 600;
    font-size: 0.85rem;
    margin-bottom: 0.15rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.2rem 0.5rem;
  }
  .plot {
    width: 100%;
  }
  .tip {
    position: absolute;
    top: 1.6rem;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    padding: 0.2rem 0.4rem;
    font-size: 0.75rem;
    white-space: pre;
    pointer-events: none;
    z-index: 2;
    border-radius: 3px;
  }
</style>
