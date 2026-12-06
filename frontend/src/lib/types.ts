/** Client-side types (camelCase; converted from the snake_case wire format in api.ts). */

export type Status = "idle" | "paused" | "running" | "ended";
export type Scope = string; // "national" | "state:<fips>" | "county:<fips>"
export type Columns = Record<string, (number | string | null)[]>;

export interface CountyMeta {
  index: number;
  fips: string;
  name: string;
  stateFips: string;
  stateAbbr: string;
  centroid: [number, number];
  population: number;
}

export interface StateMeta {
  fips: string;
  name: string;
  abbr: string;
  population: number;
}

export interface ParamSpec {
  kind: "number" | "enum";
  default: number | string;
  min?: number;
  max?: number;
  unit?: string;
  label?: string;
  step?: number;
  options?: string[];
}

export interface InterventionType {
  label: string;
  description: string;
  rampDays: number;
  params: Record<string, ParamSpec>;
  scopes: string[];
}

export interface MetricInfo {
  label: string;
  unit: string;
  fixedMax: number;
}

export interface Meta {
  version: string;
  bundle: Record<string, unknown> & { version: string; airTravelMethod: string };
  counties: CountyMeta[];
  states: StateMeta[];
  ageGroups: string[];
  nationalPopulationByAge: number[];
  metricNames: string[];
  metricInfo: Record<string, MetricInfo>;
  ruleMetrics: Record<string, RuleMetric>; // keys camelCased (snakeToCamel of the metric name)
  limits: { speeds: number[]; maxDays: number };
  defaults: Scenario;
  scenarioSchema: JsonSchema;
  interventionCatalog: Record<string, InterventionType>;
}

export interface JsonSchema {
  properties?: Record<string, JsonSchema>;
  $defs?: Record<string, JsonSchema>;
  $ref?: string;
  anyOf?: JsonSchema[];
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minItems?: number;
  maxItems?: number;
  items?: JsonSchema;
  type?: string;
  enum?: string[];
  [k: string]: unknown;
}

export interface Pathogen {
  r0: number;
  incubationDays: number;
  exposedRelativeInfectiousness: number;
  infectiousDays: number;
  asymptomaticFraction: number[];
  asymptomaticRelativeInfectiousness: number;
  hospitalizationRate: number[];
  hospitalDays: number;
  hospitalFatality: number[];
  hospitalRelativeInfectiousness: number;
  immunityDurationDays: number | null;
  vaccineImmunityDays: number | null;
}

export interface Scenario {
  schemaVersion: number;
  name: string;
  notes: string;
  pathogen: Pathogen;
  population: {
    initialImmuneFraction: number;
    initialInfected: number;
    seedCountyMode: "random_population_weighted" | "random_uniform" | "fips";
    seedCountyFips: string | null;
  };
  response: {
    publicTrust: number;
    voluntaryMaxReduction: number;
    riskHalfSaturation: number;
    riskEmaHalflifeDays: number;
    riskWeights: { local: number; state: number; national: number };
    deathsSignalWeight: number;
    voluntaryMobilityFactor: number;
    fatigueDays: number;
    fatigueStrength: number;
    mandateFatigueDays: number;
    mandateFatigueStrength: number;
  };
  mobility: { commuteTimeFraction: number; airTripDurationDays: number; airTravelScale: number };
  healthSystem: { hospitalBedsAvailablePer_1000: number; overflowMortalityMultiplier: number };
  countermeasures: {
    vaccineAvailableDay: number | null;
    vaccineEfficacy: number;
    vaccineUptakeCap: number;
    treatmentAvailableDay: number | null;
    treatmentEfficacy: number;
  };
  run: { seed: number | null; startDate: string; maxDays: number; deterministic: boolean };
  resolvedSeed?: number | null;
}

export interface Preset {
  label: string;
  note?: string; // one-line tip on what the preset shows / how to use it
  pathogen: Pathogen;
}

export interface SeedCounty {
  index: number;
  fips: string;
  name: string;
  state: string;
  stateFips: string;
}

export interface Intervention {
  id: string;
  type: string;
  scope: string;
  params: Record<string, number | string>;
  rampDays: number;
  startedTick: number;
  endedTick: number | null;
  replaces: string | null;
  ruleId: string | null; // the automatic rule that started it, if any
  warnings: string[];
  active: boolean;
}

/** An automatic intervention rule (backend plague.engine.rules). Metric names stay snake_case. */
export interface RuleUnit {
  status: "armed" | "active" | "done";
  interventionId: string | null;
  since: number | null;
  fired: number;
  waiting: string | null;
}

export interface Rule {
  id: string;
  type: string;
  params: Record<string, number | string>;
  rampDays: number;
  scope: string; // "national" | "state:<fips>" | "each_state"
  startDay: number | null;
  startMetric: string | null;
  startAbove: number | null;
  endAfterDays: number | null;
  endMetric: string | null;
  endBelow: number | null;
  repeat: boolean;
  label: string;
  createdTick: number;
  units: Record<string, RuleUnit>; // "national" or state FIPS
}

export interface RuleMetric {
  label: string;
  unit: string;
}

export interface DerivedStats {
  ifrByAge: number[];
  ifrOverall: number;
  ihrByAge: number[];
  ihrOverall: number;
  generationTimeDays: number;
  r0: number;
}

/** Per-run details (run "a" at the top level of hello; run "b" under hello.b). */
export interface RunInfo {
  simId: string | null;
  label?: string;
  branchedAt?: number | null;
  scenario?: Scenario;
  resolvedSeed?: number;
  seedCounty?: SeedCounty;
  derivedStats?: DerivedStats;
  outbreakOver?: boolean;
  interventions?: Intervention[];
  rules?: Rule[];
}

export interface Hello extends RunInfo {
  type: "hello";
  status: Status;
  day: number;
  date?: string;
  speed: number;
  maxDays?: number;
  b?: RunInfo | null; // compare mode
}

export type Point = Record<string, number | string>;

/** One run's part of a frame. */
export interface FrameRun {
  outbreakOver: boolean;
  nationalPoints: Point[];
  selectionScope?: Scope;
  selectionPoints: Point[];
  states: Record<string, Point>;
}

export interface Frame extends FrameRun {
  type: "frame";
  day: number;
  status: Status;
  ticksPerSecond: number;
  selectionScope: Scope;
  events: Record<string, unknown>[];
  runs?: number; // 2 in compare mode: the binary message then holds run "a" then run "b"
  b?: FrameRun;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  fields?: Record<string, string>;
}
