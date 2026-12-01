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
  warnings: string[];
  active: boolean;
}

export interface DerivedStats {
  ifrByAge: number[];
  ifrOverall: number;
  ihrByAge: number[];
  ihrOverall: number;
  generationTimeDays: number;
  r0: number;
}

export interface Hello {
  type: "hello";
  simId: string | null;
  status: Status;
  day: number;
  date?: string;
  speed: number;
  scenario?: Scenario;
  resolvedSeed?: number;
  seedCounty?: SeedCounty;
  derivedStats?: DerivedStats;
  outbreakOver?: boolean;
  maxDays?: number;
  interventions?: Intervention[];
}

export type Point = Record<string, number | string>;

export interface Frame {
  type: "frame";
  day: number;
  status: Status;
  ticksPerSecond: number;
  outbreakOver: boolean;
  nationalPoints: Point[];
  selectionScope: Scope;
  selectionPoints: Point[];
  states: Record<string, Point>;
  events: Record<string, unknown>[];
}

export interface ApiErrorBody {
  code: string;
  message: string;
  fields?: Record<string, string>;
}
