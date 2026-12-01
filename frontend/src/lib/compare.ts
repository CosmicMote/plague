/** Compare-mode helpers: aligning run B's series to run A's days and the A-vs-B scoreboard. */

import type { ChartSeries } from "./series";

/** Values of `arr` (indexed like `fromDays`) re-indexed to `toDays`; missing days are null. */
export function alignTo(toDays: number[], fromDays: number[], arr: (number | null)[]): (number | null)[] {
  if (fromDays.length === toDays.length && fromDays[0] === toDays[0]) return arr.slice(0, toDays.length);
  const at = new Map<number, number | null>();
  fromDays.forEach((d, i) => at.set(d, arr[i] ?? null));
  return toDays.map((d) => at.get(d) ?? null);
}

export interface ScoreRow {
  label: string;
  a: number | null;
  b: number | null;
  /** "lower": lower is better; "none": no better/worse (e.g. a day number). */
  better: "lower" | "none";
  /** For day-valued rows: shown as "day N"; the change is shown in days. */
  isDay?: boolean;
  aDay?: number | null;
  bDay?: number | null;
}

function last(arr: number[]): number | null {
  for (let i = arr.length - 1; i >= 0; i--) if (arr[i] !== null && arr[i] !== undefined) return arr[i];
  return null;
}

function peak(day: number[], arr: number[]): { v: number | null; day: number | null } {
  let v: number | null = null;
  let at: number | null = null;
  arr.forEach((x, i) => {
    if (x !== null && x !== undefined && (v === null || x > v)) {
      v = x;
      at = day[i];
    }
  });
  return { v, day: at };
}

function sum(arr: number[]): number | null {
  return arr.length ? arr.reduce((a, x) => a + (x ?? 0), 0) : null;
}

/** Headline numbers for both runs over the selected scope. `f` scales people (1 or per-100k). */
export function scoreboard(a: ChartSeries, b: ChartSeries, f: number): ScoreRow[] {
  const s = (v: number | null) => (v === null ? null : v * f);
  const pa = peak(a.day, a.H);
  const pb = peak(b.day, b.H);
  const qa = peak(a.day, a.active);
  const qb = peak(b.day, b.active);
  return [
    { label: "Deaths", a: s(last(a.cumDeaths)), b: s(last(b.cumDeaths)), better: "lower" },
    { label: "Infections so far", a: s(sum(a.newInf)), b: s(sum(b.newInf)), better: "lower" },
    { label: "Peak hospitalized", a: s(pa.v), b: s(pb.v), better: "lower", aDay: pa.day, bDay: pb.day },
    { label: "Peak active infections", a: s(qa.v), b: s(qb.v), better: "lower", aDay: qa.day, bDay: qb.day },
    { label: "Active now", a: s(last(a.active)), b: s(last(b.active)), better: "lower" },
  ];
}

/** Relative change of B vs A, e.g. -0.38 for 38% lower; null when undefined. */
export function relChange(a: number | null, b: number | null): number | null {
  if (a === null || b === null) return null;
  if (a === 0) return b === 0 ? 0 : null;
  return (b - a) / a;
}

/**
 * Per-county "how much worse is B than A" for the Δ map: B − A, negated for metrics where
 * higher is better. `bothZero` marks counties with no activity in either run.
 */
export function deltaWorse(a: Float32Array, b: Float32Array, higherIsBetter: boolean): { worse: Float32Array; bothZero: Uint8Array; abs: Float32Array } {
  const n = Math.min(a.length, b.length);
  const worse = new Float32Array(n);
  const abs = new Float32Array(n);
  const bothZero = new Uint8Array(n);
  const sign = higherIsBetter ? -1 : 1;
  for (let i = 0; i < n; i++) {
    const d = sign * (b[i] - a[i]);
    worse[i] = d;
    abs[i] = Math.abs(d);
    bothZero[i] = !(a[i] > 0) && !(b[i] > 0) ? 1 : 0;
  }
  return { worse, bothZero, abs };
}
