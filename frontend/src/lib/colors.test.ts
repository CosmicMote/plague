import { describe, expect, it } from "vitest";
import { colorFor, RAMPS, rampForMetric, ZERO_COLOR } from "./colors";

describe("map colour ramps", () => {
  it("uses viridis only for immune fraction", () => {
    expect(rampForMetric("immune_fraction")).toBe(RAMPS.viridis);
    for (const m of ["active_per_100k", "new_infections_7d_per_100k", "cumulative_deaths_per_100k", "hospitalized_per_100k"]) {
      expect(rampForMetric(m)).toBe(RAMPS.severity);
    }
  });

  it("severity ramp runs from pale yellow to deep red", () => {
    expect(colorFor(1e-9, 1, "linear", RAMPS.severity)).toEqual([0xff, 0xed, 0xa0, 255]);
    expect(colorFor(1, 1, "linear", RAMPS.severity)).toEqual([0xbd, 0x00, 0x26, 255]);
    expect(colorFor(5, 1, "linear", RAMPS.severity)).toEqual([0xbd, 0x00, 0x26, 255]); // clipped
  });

  it("zero and missing values use the zero colour", () => {
    expect(colorFor(0, 1, "log", RAMPS.severity)).toEqual(ZERO_COLOR);
    expect(colorFor(NaN, 1, "log", RAMPS.severity)).toEqual(ZERO_COLOR);
  });
});
