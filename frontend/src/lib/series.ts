/** Normalise national/state/county series into one shape for the charts. */

import type { Columns } from "./types";

export type ScopeKind = "national" | "state" | "county";

export interface ChartSeries {
  kind: ScopeKind;
  day: number[];
  population: number;
  active: number[];
  E: number[] | null;
  Ia: number[] | null;
  Is: number[] | null;
  H: number[];
  newInf: number[];
  newHosp: number[];
  newDeaths: number[];
  hospCap: number[] | null;
  cumDeaths: number[];
  immune: number[];
  rEff: number[] | null;
  mult: number[] | null;
  risk: number[] | null;
}

function col(c: Columns, k: string): number[] {
  return (c[k] ?? []) as number[];
}

export function scopeKind(scope: string): ScopeKind {
  if (scope.startsWith("state:")) return "state";
  if (scope.startsWith("county:")) return "county";
  return "national";
}

export function normalizeSeries(c: Columns, kind: ScopeKind, nationalPopulation: number): ChartSeries {
  const day = col(c, "day");
  const popCol = col(c, "population");
  const population = popCol.length ? popCol[0] : nationalPopulation;
  if (kind === "county") {
    const rec = col(c, "recovered");
    const vac = col(c, "vaccinated");
    return {
      kind,
      day,
      population,
      active: col(c, "activeInfections"),
      E: null,
      Ia: null,
      Is: null,
      H: col(c, "hospitalized"),
      newInf: col(c, "newInfections"),
      newHosp: col(c, "newHospitalizations"),
      newDeaths: col(c, "newDeaths"),
      hospCap: null,
      cumDeaths: col(c, "cumulativeDeaths"),
      immune: rec.map((r, i) => (r + vac[i]) / population),
      rEff: null,
      mult: null,
      risk: null,
    };
  }
  const R = col(c, "R");
  const V = col(c, "V");
  return {
    kind,
    day,
    population,
    active: col(c, "activeInfections"),
    E: col(c, "E"),
    Ia: col(c, "Ia"),
    Is: col(c, "Is"),
    H: col(c, "H"),
    newInf: col(c, "newInfections"),
    newHosp: col(c, "newHospitalizations"),
    newDeaths: col(c, "newDeaths"),
    hospCap: col(c, "hospitalCapacity"),
    cumDeaths: col(c, "D"),
    immune: R.map((r, i) => (r + V[i]) / population),
    rEff: kind === "national" ? col(c, "rEff") : null,
    mult: col(c, "meanContactMultiplier"),
    risk: col(c, "perceivedRiskMean"),
  };
}

/** Trailing 7-day mean. */
export function smooth7(values: number[]): number[] {
  const out = new Array<number>(values.length);
  let sum = 0;
  for (let i = 0; i < values.length; i++) {
    sum += values[i] ?? 0;
    if (i >= 7) sum -= values[i - 7] ?? 0;
    out[i] = sum / Math.min(i + 1, 7);
  }
  return out;
}

/** Append points (objects) to columns, keeping only days after the last stored day. */
export function appendPoints(columns: Columns, points: Record<string, number | string>[]): number {
  const days = (columns.day ?? []) as number[];
  let last = days.length ? days[days.length - 1] : -1;
  let added = 0;
  for (const p of points) {
    const d = p.day as number;
    if (d <= last) continue;
    const n = days.length;
    for (const [k, v] of Object.entries(p)) {
      if (!columns[k]) columns[k] = new Array(n).fill(null);
      columns[k].push(v);
    }
    for (const k of Object.keys(columns)) {
      if (columns[k].length === n) columns[k].push(null);
    }
    if (!columns.day) columns.day = days;
    last = d;
    added++;
  }
  return added;
}
