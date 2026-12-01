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

describe("SimStore compare mode", () => {
  const rec = { id: "i1", type: "distancing", scope: "national", params: {}, rampDays: 3, startedTick: 4, endedTick: null, replaces: null, warnings: [], active: true };

  function compareHello(s: SimStore) {
    s.handleMessage({ type: "hello", simId: "a1", label: "Original", status: "paused", day: 2, speed: 2, interventions: [], b: { simId: "b1", label: "Lockdown", branchedAt: 2, interventions: [] } });
    s.handleMessage({ type: "history", national: { day: [0, 1, 2], D: [0, 0, 1] }, selectionScope: "national", selection: {}, b: { national: { day: [0, 1, 2], D: [0, 0, 1] }, selection: {} } });
  }

  it("tracks run b from hello and history", () => {
    const s = new SimStore();
    compareHello(s);
    expect(s.compare).toBe(true);
    expect(s.runs.map((r) => r.label)).toEqual(["Original", "Lockdown"]);
    expect(s.b?.branchedAt).toBe(2);
    expect(s.b?.national.day).toEqual([0, 1, 2]);
  });

  it("appends frame points per run and splits the binary metrics", () => {
    const s = new SimStore();
    compareHello(s);
    s.handleMessage({ type: "frame", day: 3, status: "running", ticksPerSecond: 2, outbreakOver: false, runs: 2, nationalPoints: [{ day: 3, date: "d3", D: 2 }], selectionScope: "national", selectionPoints: [], states: {}, events: [], b: { outbreakOver: true, nationalPoints: [{ day: 3, date: "d3", D: 1 }], selectionPoints: [], states: {} } });
    expect(s.a.national.D).toEqual([0, 0, 1, 2]);
    expect(s.b?.national.D).toEqual([0, 0, 1, 1]);
    expect(s.b?.outbreakOver).toBe(true);
    expect(s.allOutbreaksOver).toBe(false);
    s.handleMetrics(new Float32Array([1, 2, 3, 4, 5, 6]));
    expect(Array.from(s.a.metrics!)).toEqual([1, 2, 3]);
    expect(Array.from(s.b!.metrics!)).toEqual([4, 5, 6]);
  });

  it("routes intervention events to the right run", () => {
    const s = new SimStore();
    compareHello(s);
    s.handleMessage({ type: "event", event: "intervention_started", intervention: rec, run: "b" });
    expect(s.b?.interventions).toHaveLength(1);
    expect(s.interventions).toHaveLength(0); // run "a"
  });

  it("returns to a single run when hello has no b", () => {
    const s = new SimStore();
    compareHello(s);
    s.handleMessage({ type: "hello", simId: "b1", label: "Lockdown", status: "paused", day: 2, speed: 2, interventions: [], b: null });
    expect(s.compare).toBe(false);
    expect(s.b).toBeNull();
    expect(s.runs).toHaveLength(1);
    expect(s.simId).toBe("b1");
    s.handleMessage({ type: "frame", day: 3, status: "paused", ticksPerSecond: 2, outbreakOver: false, nationalPoints: [], selectionScope: "national", selectionPoints: [], states: {}, events: [] });
    s.handleMetrics(new Float32Array([7, 8]));
    expect(Array.from(s.a.metrics!)).toEqual([7, 8]);
  });
});
