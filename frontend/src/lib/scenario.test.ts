import { describe, expect, it } from "vitest";
import { scenarioDiff } from "./scenario";
import type { Scenario } from "./types";

describe("scenarioDiff", () => {
  it("lists differing settings, ignoring name, notes and run settings", () => {
    const a = { name: "A", notes: "", pathogen: { r0: 2.8, asymptomaticFraction: [0.5, 0.4] }, population: { initialInfected: 10 }, run: { seed: 1 } } as unknown as Scenario;
    const b = { name: "B", notes: "x", pathogen: { r0: 3.5, asymptomaticFraction: [0.5, 0.3] }, population: { initialInfected: 10 }, run: { seed: 2 } } as unknown as Scenario;
    expect(scenarioDiff(a, b)).toEqual([
      { path: "pathogen.r0", a: 2.8, b: 3.5 },
      { path: "pathogen.asymptomaticFraction", a: [0.5, 0.4], b: [0.5, 0.3] },
    ]);
    expect(scenarioDiff(a, a)).toEqual([]);
  });
});
