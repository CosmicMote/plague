import { describe, expect, it } from "vitest";
import { ageChart, cumulativeStack } from "./ageCharts";
import { ageSlice, normalizeSeries } from "./series";

const style = { labels: ["young", "old"], colors: ["#111111", "#222222"], surface: "#ffffff" };

describe("ageChart", () => {
  it("stacks groups into running totals with one band per upper group", () => {
    expect(cumulativeStack([[1, 2, null], [10, 20, 30]])).toEqual([[1, 2, 0], [11, 22, 30]]);
    const c = ageChart([0, 1, 2], [[1, 2, 3], [10, 20, 30]], { ...style, stack: true });
    expect(c.data).toEqual([[0, 1, 2], [1, 2, 3], [11, 22, 33]]);
    expect(c.bands).toEqual([{ series: [2, 1] }]);
    // The legend shows the group's own value, recovered from the stack.
    const value = c.series[2].value as (u: unknown, v: number, si: number, i: number) => string;
    expect(value({ data: c.data }, 22, 2, 1)).toBe("20");
  });

  it("draws plain lines when not stacked", () => {
    const c = ageChart([0, 1], [[1, 2], [3, 4]], { ...style, stack: false });
    expect(c.data).toEqual([[0, 1], [1, 2], [3, 4]]);
    expect(c.bands).toBeUndefined();
    expect(c.series.map((s) => s.label)).toEqual([undefined, "young", "old"]);
  });
});

describe("per-age series", () => {
  const cols = {
    day: [0, 1],
    activeInfections: [5, 9],
    R: [0, 2],
    V: [0, 0],
    ...Object.fromEntries(
      [0, 1].flatMap((a) => [
        [`populationAge${a}`, [a === 0 ? 100 : 300, null]],
        [`activeInfectionsAge${a}`, a === 0 ? [2, 4] : [3, 5]],
        [`hospitalizedAge${a}`, [0, a]],
        [`newInfectionsAge${a}`, [0, 1]],
        [`newHospitalizationsAge${a}`, [0, 0]],
        [`newDeathsAge${a}`, [0, 0]],
        [`cumulativeDeathsAge${a}`, [0, 0]],
        [`immuneAge${a}`, [0, a === 0 ? 50 : 30]],
        [`cumulativeInfectionsAge${a}`, [2, 3]],
        [`cumulativeHospitalizationsAge${a}`, [0, 1]],
      ]),
    ),
  };

  it("reads age columns for national/state scopes but not counties", () => {
    const s = normalizeSeries(cols, "national", 400);
    expect(s.byAge?.pop).toEqual([100, 300]);
    expect(s.byAge?.values.activeInfections).toEqual([[2, 4], [3, 5]]);
    expect(normalizeSeries(cols, "county", 400).byAge).toBeNull();
    expect(normalizeSeries({ day: [0], activeInfections: [1] }, "national", 1).byAge).toBeNull();
  });

  it("slices one age group with rates relative to that group", () => {
    const s = ageSlice(normalizeSeries(cols, "national", 400), 1);
    expect(s.population).toBe(300);
    expect(s.active).toEqual([3, 5]);
    expect(s.immune).toEqual([0, 0.1]);
    expect(s.hospCap).toBeNull();
    expect(s.byAge).toBeNull();
  });
});
