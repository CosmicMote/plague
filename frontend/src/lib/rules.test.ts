import { describe, expect, it } from "vitest";
import { describeRule, ruleFiredText, ruleStatus } from "./rules";
import type { Meta, Rule, RuleUnit } from "./types";

const meta = {
  states: [
    { fips: "06", name: "California", abbr: "CA", population: 1 },
    { fips: "48", name: "Texas", abbr: "TX", population: 1 },
  ],
  interventionCatalog: { distancing: { label: "Social distancing / lockdown" } },
  ruleMetrics: {
    hospitalizedPer_100k: { label: "Hospitalized", unit: "per 100k" },
    hospitalOccupancy: { label: "Hospital occupancy", unit: "fraction of beds" },
  },
} as unknown as Meta;

const unit = (u: Partial<RuleUnit> = {}): RuleUnit => ({ status: "armed", interventionId: null, since: null, fired: 0, waiting: null, ...u });

function rule(r: Partial<Rule>): Rule {
  return {
    id: "r",
    type: "distancing",
    params: {},
    rampDays: 3,
    scope: "national",
    startDay: null,
    startMetric: null,
    startAbove: null,
    endAfterDays: null,
    endMetric: null,
    endBelow: null,
    repeat: false,
    label: "",
    createdTick: 0,
    units: { national: unit() },
    ...r,
  };
}

describe("rule text", () => {
  it("describes metric rules with hysteresis", () => {
    const r = rule({ scope: "each_state", startMetric: "hospitalized_per_100k", startAbove: 20, endMetric: "hospitalized_per_100k", endBelow: 5, repeat: true });
    expect(describeRule(r, meta)).toBe(
      "Social distancing / lockdown in each state separately. Starts when hospitalized rises above 20 per 100k; ends when it falls below 5 per 100k; repeats.",
    );
  });

  it("describes day rules and fraction thresholds", () => {
    expect(describeRule(rule({ scope: "state:48", startDay: 40, endAfterDays: 30 }), meta)).toBe(
      "Social distancing / lockdown in Texas. Starts on day 40; ends after 30 days.",
    );
    expect(describeRule(rule({ startMetric: "hospital_occupancy", startAbove: 0.85 }), meta)).toContain("above 85% of beds; runs until you end it.");
  });

  it("summarises status for one area and for each state", () => {
    expect(ruleStatus(rule({ startDay: 9 }), meta).text).toBe("Starts on day 9");
    expect(ruleStatus(rule({ units: { national: unit({ status: "active", since: 12, fired: 1 }) } }), meta)).toEqual({ text: "Active since day 12", active: true });
    expect(ruleStatus(rule({ units: { national: unit({ waiting: "Vaccination is available on day 50" }) } }), meta).text).toBe("Due, waiting: Vaccination is available on day 50");
    const each = rule({ scope: "each_state", units: { "06": unit({ status: "active", since: 3, fired: 2 }), "48": unit({ status: "done", fired: 1 }) } });
    expect(ruleStatus(each, meta).text).toBe("Active in 1 state (CA) · finished in 1 · started 3 times in all");
  });

  it("words toasts by area", () => {
    expect(ruleFiredText(rule({ label: "Hospital trigger" }), ["06", "48"], [], 30, meta)).toBe("Rule “Hospital trigger” started in CA, TX on day 30.");
    expect(ruleFiredText(rule({}), [], ["national"], 31, meta)).toBe("Rule “Social distancing / lockdown” ended nationally on day 31.");
    expect(ruleFiredText(rule({}), ["48"], ["06"], [89, 102], meta)).toBe("Rule “Social distancing / lockdown” started in TX, ended in CA on days 89–102.");
  });
});
