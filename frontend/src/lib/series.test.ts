import { describe, expect, it } from "vitest";
import { appendPoints, normalizeSeries, smooth7 } from "./series";
import type { Columns } from "./types";

describe("series helpers", () => {
  it("appends only newer days and keeps columns aligned", () => {
    const cols: Columns = { day: [0, 1], a: [1, 2] };
    const added = appendPoints(cols, [
      { day: 1, a: 99 },
      { day: 2, a: 3, b: 7 },
      { day: 3, a: 4 },
    ]);
    expect(added).toBe(2);
    expect(cols.day).toEqual([0, 1, 2, 3]);
    expect(cols.a).toEqual([1, 2, 3, 4]);
    expect(cols.b).toEqual([null, null, 7, null]);
  });

  it("smooths with a trailing 7-day mean", () => {
    expect(smooth7([7, 7, 7, 7, 7, 7, 7, 14])).toEqual([7, 7, 7, 7, 7, 7, 7, 8]);
  });

  it("normalises county series with immune fraction", () => {
    const s = normalizeSeries(
      { day: [0, 1], activeInfections: [1, 2], recovered: [0, 10], vaccinated: [0, 10], population: [100, 100] },
      "county",
      1000,
    );
    expect(s.immune).toEqual([0, 0.2]);
    expect(s.rEff).toBeNull();
    expect(s.hospCap).toBeNull();
  });
});
