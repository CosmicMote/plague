/** Scenario-form helpers: ranges from the server's JSON schema, validation, derived stats. */

import type { JsonSchema, Pathogen, Scenario } from "./types";

export interface FieldSpec {
  min?: number;
  max?: number;
  exclusiveMin?: number;
  exclusiveMax?: number;
  nullable: boolean;
  integer: boolean;
  isArray: boolean;
}

function deref(root: JsonSchema, s: JsonSchema | undefined): JsonSchema | undefined {
  if (!s) return undefined;
  if (s.$ref) {
    const name = s.$ref.split("/").pop()!;
    return root.$defs?.[name];
  }
  return s;
}

/** Look up a field schema by dotted camelCase path (e.g. "pathogen.r0"). */
export function fieldSpec(root: JsonSchema, path: string): FieldSpec {
  let node: JsonSchema | undefined = root;
  for (const part of path.split(".")) node = deref(root, deref(root, node)?.properties?.[part]);
  const spec: FieldSpec = { nullable: false, integer: false, isArray: false };
  if (!node) return spec;
  const variants = node.anyOf ?? [node];
  for (const v0 of variants) {
    const v = deref(root, v0) ?? v0;
    if (v.type === "null") {
      spec.nullable = true;
      continue;
    }
    const target = v.type === "array" ? (deref(root, v.items) ?? v.items ?? v) : v;
    if (v.type === "array") spec.isArray = true;
    if (target.type === "integer") spec.integer = true;
    if (target.minimum !== undefined) spec.min = target.minimum;
    if (target.maximum !== undefined) spec.max = target.maximum;
    if (target.exclusiveMinimum !== undefined) spec.exclusiveMin = target.exclusiveMinimum;
    if (target.exclusiveMaximum !== undefined) spec.exclusiveMax = target.exclusiveMaximum;
  }
  return spec;
}

export function checkValue(v: unknown, spec: FieldSpec): string | null {
  if (v === null || v === undefined || v === "") return spec.nullable ? null : "required";
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return "must be a number";
  if (spec.integer && !Number.isInteger(n)) return "must be a whole number";
  if (spec.min !== undefined && n < spec.min) return `must be ≥ ${spec.min}`;
  if (spec.max !== undefined && n > spec.max) return `must be ≤ ${spec.max}`;
  if (spec.exclusiveMin !== undefined && n <= spec.exclusiveMin) return `must be > ${spec.exclusiveMin}`;
  if (spec.exclusiveMax !== undefined && n >= spec.exclusiveMax) return `must be < ${spec.exclusiveMax}`;
  return null;
}

/** Numeric fields validated client-side (server validates everything again). */
export const NUMERIC_FIELDS: string[] = [
  "pathogen.r0",
  "pathogen.incubationDays",
  "pathogen.exposedRelativeInfectiousness",
  "pathogen.infectiousDays",
  "pathogen.asymptomaticFraction",
  "pathogen.asymptomaticRelativeInfectiousness",
  "pathogen.hospitalizationRate",
  "pathogen.hospitalDays",
  "pathogen.hospitalFatality",
  "pathogen.hospitalRelativeInfectiousness",
  "pathogen.immunityDurationDays",
  "pathogen.vaccineImmunityDays",
  "population.initialImmuneFraction",
  "population.initialInfected",
  "response.publicTrust",
  "response.voluntaryMaxReduction",
  "response.riskHalfSaturation",
  "response.riskEmaHalflifeDays",
  "response.riskWeights.local",
  "response.riskWeights.state",
  "response.riskWeights.national",
  "response.deathsSignalWeight",
  "response.voluntaryMobilityFactor",
  "response.fatigueDays",
  "response.fatigueStrength",
  "response.mandateFatigueDays",
  "response.mandateFatigueStrength",
  "mobility.commuteTimeFraction",
  "mobility.airTripDurationDays",
  "mobility.airTravelScale",
  "healthSystem.hospitalBedsAvailablePer_1000",
  "healthSystem.overflowMortalityMultiplier",
  "countermeasures.vaccineAvailableDay",
  "countermeasures.vaccineEfficacy",
  "countermeasures.vaccineUptakeCap",
  "countermeasures.treatmentAvailableDay",
  "countermeasures.treatmentEfficacy",
  "run.seed",
  "run.maxDays",
];

export function getPath(obj: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], obj);
}

export function validateScenario(sc: Scenario, schema: JsonSchema): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const path of NUMERIC_FIELDS) {
    const spec = fieldSpec(schema, path);
    const v = getPath(sc, path);
    if (spec.isArray) {
      const arr = v as unknown[];
      if (!Array.isArray(arr) || arr.length !== 5) errors[path] = "needs 5 values";
      else
        arr.forEach((x, i) => {
          const e = checkValue(x, { ...spec, nullable: false });
          if (e) errors[`${path}.${i}`] = e;
        });
    } else {
      const e = checkValue(v, spec);
      if (e) errors[path] = e;
    }
  }
  const w = sc.response.riskWeights;
  if (Math.abs(w.local + w.state + w.national - 1) > 1e-6) errors["response.riskWeights"] = "weights must sum to 1";
  if (sc.population.seedCountyMode === "fips" && !/^\d{5}$/.test(sc.population.seedCountyFips ?? ""))
    errors["population.seedCountyFips"] = "choose a county";
  if (!sc.name.trim()) errors.name = "required";
  if (sc.run.seed !== null && sc.run.seed > Number.MAX_SAFE_INTEGER)
    errors["run.seed"] = `must be ≤ ${Number.MAX_SAFE_INTEGER} (larger integers lose precision in the browser)`;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(sc.run.startDate)) errors["run.startDate"] = "invalid date";
  return errors;
}

export function derivedStats(p: Pathogen, popByAge: number[]) {
  const total = popByAge.reduce((a, b) => a + b, 0) || 1;
  const ihr = p.hospitalizationRate.map((h, i) => (1 - p.asymptomaticFraction[i]) * h);
  const ifr = ihr.map((x, i) => x * p.hospitalFatality[i]);
  const w = popByAge.map((n) => n / total);
  return {
    ifrByAge: ifr,
    ifrOverall: ifr.reduce((a, x, i) => a + x * w[i], 0),
    ihrByAge: ihr,
    ihrOverall: ihr.reduce((a, x, i) => a + x * w[i], 0),
    generationTimeDays: p.incubationDays + p.infectiousDays,
  };
}

export function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v));
}

export interface ScenarioDiff {
  path: string;
  a: unknown;
  b: unknown;
}

/** Settings where scenario B differs from A, ignoring the name, notes and run settings
 * (run settings are shared in compare mode). Arrays are compared as whole values. */
export function scenarioDiff(a: Scenario, b: Scenario): ScenarioDiff[] {
  const out: ScenarioDiff[] = [];
  const skip = new Set(["name", "notes", "run", "resolvedSeed"]);
  const walk = (x: unknown, y: unknown, path: string) => {
    const isObj = (v: unknown) => v !== null && typeof v === "object" && !Array.isArray(v);
    if (isObj(x) && isObj(y)) {
      const keys = new Set([...Object.keys(x as object), ...Object.keys(y as object)]);
      for (const k of keys) {
        if (!path && skip.has(k)) continue;
        walk((x as Record<string, unknown>)[k], (y as Record<string, unknown>)[k], path ? `${path}.${k}` : k);
      }
    } else if (JSON.stringify(x) !== JSON.stringify(y)) {
      out.push({ path, a: x, b: y });
    }
  };
  walk(a, b, "");
  return out;
}
