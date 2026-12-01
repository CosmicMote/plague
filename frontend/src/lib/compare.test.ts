import { describe, expect, it } from "vitest";
import { alignTo, deltaWorse, relChange, scoreboard } from "./compare";
import { normalizeSeries } from "./series";

describe("compare helpers", () => {
  it("aligns run B to run A's days", () => {
    expect(alignTo([0, 1, 2], [0, 1, 2], [5, 6, 7])).toEqual([5, 6, 7]);
    expect(alignTo([0, 1, 2], [0, 1], [5, 6])).toEqual([5, 6, null]);
    expect(alignTo([1, 2], [0, 1, 2], [5, 6, 7])).toEqual([6, 7]);
  });

  it("computes the scoreboard", () => {
    const mk = (H: number[], D: number[], inf: number[]) =>
      normalizeSeries({ day: [0, 1, 2], H, D, newInfections: inf, activeInfections: H }, "national", 1000);
    const rows = scoreboard(mk([0, 5, 2], [0, 1, 3], [1, 4, 2]), mk([0, 2, 3], [0, 0, 1], [1, 2, 1]), 1);
    const by = Object.fromEntries(rows.map((r) => [r.label, r]));
    expect(by["Deaths"]).toMatchObject({ a: 3, b: 1 });
    expect(by["Infections so far"]).toMatchObject({ a: 7, b: 4 });
    expect(by["Peak hospitalized"]).toMatchObject({ a: 5, aDay: 1, b: 3, bDay: 2 });
    expect(by["Active now"]).toMatchObject({ a: 2, b: 3 });
  });

  it("relative change", () => {
    expect(relChange(100, 62)).toBeCloseTo(-0.38);
    expect(relChange(0, 0)).toBe(0);
    expect(relChange(0, 5)).toBeNull();
    expect(relChange(null, 5)).toBeNull();
  });
});

describe("deltaWorse", () => {
  it("is B − A, flipped when higher is better", () => {
    const a = new Float32Array([10, 0, 5, 0]);
    const b = new Float32Array([4, 0, 5, 3]);
    const d = deltaWorse(a, b, false);
    expect(Array.from(d.worse)).toEqual([-6, 0, 0, 3]);
    expect(Array.from(d.bothZero)).toEqual([0, 1, 0, 0]);
    expect(Array.from(deltaWorse(a, b, true).worse)).toEqual([6, -0, -0, -3]);
  });
});
