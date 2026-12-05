/** uPlot data/series for one metric broken down by age group: one line per group, or stacked
 * areas whose top edge is the all-ages total. */

import type uPlot from "uplot";

export interface AgeChartStyle {
  labels: string[]; // one per age group, youngest first
  colors: string[]; // one per age group (AGE_COLORS)
  surface: string; // chart background, drawn as the gap between stacked bands
  stack: boolean;
}

export interface ChartSpec {
  data: uPlot.AlignedData;
  series: uPlot.Series[];
  bands?: uPlot.Band[];
}

function fmtPeople(v: number): string {
  return Math.round(v).toLocaleString("en-US");
}

/** Running totals across groups: out[a][i] = sum of per[0..a][i] (nulls count as 0). */
export function cumulativeStack(per: (number | null)[][]): number[][] {
  const out: number[][] = [];
  per.forEach((arr, a) => out.push(arr.map((v, i) => (v ?? 0) + (a > 0 ? out[a - 1][i] : 0))));
  return out;
}

/** `per[a]` holds age group a's values by day, already in the chart's unit. */
export function ageChart(day: number[], per: (number | null)[][], style: AgeChartStyle): ChartSpec {
  const { labels, colors, surface, stack } = style;
  if (!stack) {
    return {
      data: [day, ...per] as uPlot.AlignedData,
      series: [{}, ...per.map((_, a) => ({ label: labels[a] ?? `Age ${a}`, stroke: colors[a], width: 1.5 }))],
    };
  }
  // Series a is the running total through group a; band [a, a-1] fills group a's slice, and
  // group 0 fills down to zero. The legend shows each group's own value, not the running total.
  const series: uPlot.Series[] = per.map((_, a) => ({
    label: labels[a] ?? `Age ${a}`,
    stroke: surface,
    width: 1,
    fill: colors[a],
    points: { show: false, stroke: colors[a], fill: colors[a] },
    value: (u: uPlot, v: number | null, si: number, i: number | null) => {
      if (v === null || i === null) return "--";
      const below = si > 1 ? ((u.data[si - 1][i] as number | null) ?? 0) : 0;
      return fmtPeople(v - below);
    },
  }));
  const bands: uPlot.Band[] = per.slice(1).map((_, k) => ({ series: [k + 2, k + 1] as [number, number] }));
  return { data: [day, ...cumulativeStack(per)] as uPlot.AlignedData, series: [{}, ...series], bands };
}
