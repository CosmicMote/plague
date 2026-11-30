import { describe, expect, it } from "vitest";
import { camelToSnake, snakeToCamel, toCamel, toSnake } from "./case";

describe("casing boundary", () => {
  it("converts simple keys both ways", () => {
    expect(snakeToCamel("incubation_days")).toBe("incubationDays");
    expect(camelToSnake("incubationDays")).toBe("incubation_days");
  });

  it("round-trips keys with digits after underscores", () => {
    for (const k of ["doses_per_100k_per_day", "hospital_beds_available_per_1000", "new_infections_7d_per_100k", "r0", "capacity_per_100k_per_day"]) {
      expect(camelToSnake(snakeToCamel(k))).toBe(k);
    }
  });

  it("leaves FIPS keys and compartment names alone", () => {
    expect(toCamel({ "06": { Ia: 1, Is: 2, new_deaths: 3 } })).toEqual({ "06": { Ia: 1, Is: 2, newDeaths: 3 } });
    expect(toSnake({ "06": { Ia: 1 } })).toEqual({ "06": { Ia: 1 } });
  });

  it("converts nested objects and arrays but not values", () => {
    const wire = { scenario: { run: { start_date: "2026-12-01" }, population: { seed_county_mode: "random_uniform" } }, list: [{ ended_tick: null }] };
    const client = toCamel<Record<string, unknown>>(wire);
    expect(client).toEqual({ scenario: { run: { startDate: "2026-12-01" }, population: { seedCountyMode: "random_uniform" } }, list: [{ endedTick: null }] });
    expect(toSnake(client)).toEqual(wire);
  });

  it("round-trips a full scenario-shaped object", () => {
    const wire = {
      schema_version: 1,
      pathogen: { r0: 2.5, asymptomatic_fraction: [0.5, 0.4, 0.3, 0.2, 0.1], immunity_duration_days: null },
      health_system: { hospital_beds_available_per_1000: 1 },
      response: { risk_weights: { local: 0.4, state: 0.4, national: 0.2 } },
    };
    expect(toSnake(toCamel(wire))).toEqual(wire);
  });
});
