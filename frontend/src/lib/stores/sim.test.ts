import { describe, expect, it } from "vitest";
import { SimStore } from "./sim.svelte";

function hello(store: SimStore) {
  store.handleMessage({ type: "hello", simId: "s1", status: "paused", day: 0, speed: 2, interventions: [] });
  store.handleMessage({ type: "history", national: { day: [0], activeInfections: [10] }, selectionScope: "national", selection: { day: [0] } });
}

describe("SimStore message handling", () => {
  it("applies hello and history", () => {
    const s = new SimStore();
    hello(s);
    expect(s.simId).toBe("s1");
    expect(s.national.day).toEqual([0]);
  });

  it("appends frame points and ignores duplicates", () => {
    const s = new SimStore();
    hello(s);
    const frame = { type: "frame", day: 2, status: "running", ticksPerSecond: 5, outbreakOver: false, nationalPoints: [{ day: 1, date: "d1", activeInfections: 11 }, { day: 2, date: "d2", activeInfections: 12 }], selectionScope: "national", selectionPoints: [], states: {}, events: [] };
    s.handleMessage(frame);
    s.handleMessage({ ...frame, nationalPoints: [{ day: 2, date: "d2", activeInfections: 999 }] });
    expect(s.national.day).toEqual([0, 1, 2]);
    expect(s.national.activeInfections).toEqual([10, 11, 12]);
    expect(s.day).toBe(2);
    expect(s.status).toBe("running");
    expect(s.date).toBe("d2");
  });

  it("drops selection points for a stale scope", () => {
    const s = new SimStore();
    hello(s);
    s.selectionScope = "state:06";
    s.handleMessage({ type: "selection", scope: "state:06", series: { day: [0, 1], H: [0, 1] } });
    s.handleMessage({ type: "frame", day: 2, status: "paused", ticksPerSecond: 2, outbreakOver: false, nationalPoints: [], selectionScope: "national", selectionPoints: [{ day: 2, H: 5 }], states: {}, events: [] });
    expect(s.selection.day).toEqual([0, 1]);
    s.handleMessage({ type: "frame", day: 2, status: "paused", ticksPerSecond: 2, outbreakOver: false, nationalPoints: [], selectionScope: "state:06", selectionPoints: [{ day: 2, H: 5 }], states: {}, events: [] });
    expect(s.selection.H).toEqual([0, 1, 5]);
  });

  it("tracks interventions from events", () => {
    const s = new SimStore();
    hello(s);
    const rec = { id: "a", type: "distancing", scope: "national", params: {}, rampDays: 3, startedTick: 4, endedTick: null, replaces: null, warnings: [], active: true };
    s.handleMessage({ type: "event", event: "intervention_started", intervention: rec });
    expect(s.interventions).toHaveLength(1);
    s.handleMessage({ type: "event", event: "intervention_ended", intervention: { ...rec, endedTick: 9, active: false } });
    expect(s.interventions).toHaveLength(1);
    expect(s.interventions[0].endedTick).toBe(9);
    s.handleMessage({ type: "event", event: "status", status: "ended" });
    expect(s.status).toBe("ended");
  });

  it("clears data when the sim is deleted", () => {
    const s = new SimStore();
    hello(s);
    s.handleMessage({ type: "hello", simId: null, status: "idle", day: 0, speed: 2 });
    expect(s.national).toEqual({});
    expect(s.simId).toBeNull();
  });
});
