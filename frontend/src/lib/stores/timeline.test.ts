import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunState } from "./sim.svelte";
import { Timeline } from "./timeline.svelte";

// A fake server: frame for day d is [d], answered when the test resolves it.
function setup(liveDay = 10) {
  const run = { key: "a", simId: "s1", metrics: new Float32Array([liveDay]) } as unknown as RunState;
  const pending: { url: string; resolve: () => void }[] = [];
  const fetcher = (url: string) =>
    new Promise<ArrayBuffer>((resolve) => {
      const day = Number(/day=(\d+)/.exec(url)?.[1] ?? -1);
      const body = url.includes("/peaks") ? new TextEncoder().encode('{"peaks":{"m":5}}').buffer : new Float32Array([day]).buffer;
      pending.push({ url, resolve: () => resolve(body as ArrayBuffer) });
    });
  const t = new Timeline();
  let day = liveDay;
  t.attach(() => [run], () => day, fetcher);
  const flush = async () => {
    while (pending.length) pending.shift()!.resolve();
    await new Promise((r) => setTimeout(r, 0));
  };
  return { t, run, pending, flush, setLive: (d: number) => (day = d) };
}

describe("map timeline", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] }));
  afterEach(() => vi.useRealTimers());

  it("shows the live frame until a past day is chosen, and the latest day means live", async () => {
    const { t, run, flush } = setup();
    expect(t.metrics(run)?.[0]).toBe(10);
    t.seek(3);
    await flush();
    expect(t.day).toBe(3);
    expect(t.metrics(run)?.[0]).toBe(3);
    expect(t.peaks.a).toEqual({ m: 5 });
    t.seek(10);
    expect(t.day).toBeNull();
    expect(t.metrics(run)?.[0]).toBe(10);
  });

  it("keeps one request in flight while scrubbing and then fetches the newest day", async () => {
    const { t, run, pending, flush } = setup();
    t.seek(1);
    t.seek(2);
    t.seek(3);
    expect(pending.filter((p) => p.url.includes("/map?")).map((p) => p.url)).toEqual(["/api/sim/map?day=1&run=a"]);
    expect(t.metrics(run)?.[0]).toBe(10); // still drawing the last frame while loading
    await flush(); // day 1 lands; day 3 (the newest wanted) is requested next
    expect(pending.map((p) => p.url)).toEqual(["/api/sim/map?day=3&run=a"]);
    expect(t.metrics(run)?.[0]).toBe(1);
    await flush();
    expect(t.metrics(run)?.[0]).toBe(3);
  });

  it("replays only as fast as frames arrive, then returns to live", async () => {
    const { t, run, flush } = setup(4);
    t.play(); // from day 0
    expect(t.day).toBe(0);
    vi.advanceTimersByTime(100); // day 1 not loaded yet: wait
    expect(t.day).toBe(0);
    await flush();
    vi.advanceTimersByTime(100);
    expect(t.day).toBe(1);
    expect(t.metrics(run)?.[0]).toBe(1);
    await flush();
    vi.advanceTimersByTime(100);
    await flush();
    vi.advanceTimersByTime(100);
    expect(t.day).toBe(3);
    vi.advanceTimersByTime(100); // day 4 is the live day
    expect(t.day).toBeNull();
    expect(t.playing).toBe(false);
  });
});
