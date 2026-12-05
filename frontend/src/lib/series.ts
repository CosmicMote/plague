/** Normalise national/state/county series into one shape for the charts. */

import type { Columns } from "./types";

export type ScopeKind = "national" | "state" | "county";

/** Per-age-group fields sent for national and state scopes as `<field>Age<a>` (backend AGE_FIELDS). */
export const AGE_FIELDS = [
  "activeInfections",
  "hospitalized",
  "newInfections",
  "newHospitalizations",
  "newDeaths",
  "cumulativeDeaths",
  "immune",
  "cumulativeInfections",
  "cumulativeHospitalizations",
] as const;
export type AgeField = (typeof AGE_FIELDS)[number];

export function ageKey(field: string, age: number): string {
  return `${field}Age${age}`;
}

/** Per-age series for one scope: `values[field][age][dayIndex]`, people (not rates). */
export interface AgeSeries {
  pop: number[];
  values: Record<AgeField, number[][]>;
}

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
  /** Per-age breakdown (national and state scopes only; null for counties). */
  byAge: AgeSeries | null;
}

function col(c: Columns, k: string): number[] {
  return (c[k] ?? []) as number[];
}

export function scopeKind(scope: string): ScopeKind {
  if (scope.startsWith("state:")) return "state";
  if (scope.startsWith("county:")) return "county";
  return "national";
}

/** Read the per-age columns, or null when the scope has none (counties, older runs). */
export function readAgeSeries(c: Columns): AgeSeries | null {
  const pop: number[] = [];
  for (let a = 0; c[ageKey("population", a)]?.length; a++) pop.push(col(c, ageKey("population", a))[0]);
  if (!pop.length || !AGE_FIELDS.every((f) => c[ageKey(f, 0)])) return null;
  const values = {} as Record<AgeField, number[][]>;
  for (const f of AGE_FIELDS) values[f] = pop.map((_, a) => col(c, ageKey(f, a)));
  return { pop, values };
}

/** The series restricted to one age group: the same shape, so every chart works unchanged.
 * Rates (per 100k, immune fraction) become rates within that age group. Quantities with no
 * age dimension (hospital capacity, the compartment split) are dropped; R_eff and behaviour
 * stay whole-population. */
export function ageSlice(s: ChartSeries, age: number): ChartSeries {
  const g = s.byAge;
  if (!g || age < 0 || age >= g.pop.length) return s;
  const v = g.values;
  const pop = g.pop[age];
  return {
    ...s,
    population: pop,
    active: v.activeInfections[age],
    E: null,
    Ia: null,
    Is: null,
    H: v.hospitalized[age],
    newInf: v.newInfections[age],
    newHosp: v.newHospitalizations[age],
    newDeaths: v.newDeaths[age],
    hospCap: null,
    cumDeaths: v.cumulativeDeaths[age],
    immune: v.immune[age].map((x) => x / (pop || 1)),
    byAge: null,
  };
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
      byAge: null,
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
    byAge: readAgeSeries(c),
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
