/** Map timeline: show the map at a past day, or replay the run on it.
 *
 * `day === null` means live: the map draws each run's latest frame. Otherwise the map draws
 * that day's county metrics, fetched from /api/sim/map and cached per run id and day (past days
 * never change). While a day is loading the map keeps the last frame it drew, so scrubbing and
 * replay never flash empty. Charts and the rest of the UI stay live; they only mark the day. */

import { appUrl } from "../api";
import type { RunKey, RunState } from "./sim.svelte";

const CACHE_LIMIT = 150; // frames (~62 KB each with ~3,100 counties)
const PREFETCH = 4; // days fetched ahead during replay
export const REPLAY_RATES = [5, 10, 20, 40]; // days per second

type Fetcher = (url: string) => Promise<ArrayBuffer>;

const defaultFetch: Fetcher = async (url) => {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.arrayBuffer();
};

export class Timeline {
  /** Day the map shows, or null for live. */
  day = $state<number | null>(null);
  playing = $state(false);
  rate = $state(10);
  /** Bumped when a frame the map should draw arrives. */
  version = $state(0);
  /** Per run key: per map metric, the run's highest daily auto-range value (null until loaded). */
  peaks = $state.raw<Partial<Record<RunKey, Record<string, number>>>>({});

  private cache = new Map<string, Float32Array>();
  private shown: Partial<Record<RunKey, Float32Array>> = {};
  private inflight = new Set<string>();
  private timer: ReturnType<typeof setInterval> | null = null;
  private runs: () => RunState[] = () => [];
  private liveDay: () => number = () => 0;
  private fetcher: Fetcher = defaultFetch;

  /** Wire the timeline to the session (done once by the component that owns the controls). */
  attach(runs: () => RunState[], liveDay: () => number, fetcher: Fetcher = defaultFetch): void {
    this.runs = runs;
    this.liveDay = liveDay;
    this.fetcher = fetcher;
  }

  /** The metrics the map draws for a run: live, the replay day's, or (loading) the last drawn. */
  metrics(r: RunState): Float32Array | null {
    if (this.day === null) return r.metrics;
    return this.cache.get(key(r, this.day)) ?? this.shown[r.key] ?? r.metrics;
  }

  /** Show a past day; the latest day (or later) means live. */
  seek(day: number): void {
    const last = this.liveDay();
    if (day >= last) {
      this.goLive();
      return;
    }
    const d = Math.max(0, Math.round(day));
    if (this.day === null) this.loadPeaks();
    this.day = d;
    this.request(d);
  }

  goLive(): void {
    this.stop();
    this.day = null;
    this.shown = {};
  }

  /** Replay from the shown day (from day 0 when live), advancing only once frames are loaded. */
  play(): void {
    if (this.day === null) this.seek(0);
    if (this.day === null) return; // nothing to replay yet (day 0 is live)
    this.playing = true;
    this.restartTimer();
  }

  stop(): void {
    this.playing = false;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  setRate(rate: number): void {
    this.rate = rate;
    if (this.playing) this.restartTimer();
  }

  /** Forget everything (a new run started). */
  reset(): void {
    this.goLive();
    this.cache.clear();
    this.inflight.clear();
    this.peaks = {};
  }

  private restartTimer(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = setInterval(() => this.tick(), 1000 / this.rate);
  }

  private tick(): void {
    if (this.day === null) return this.stop();
    const next = this.day + 1;
    if (next >= this.liveDay()) return this.goLive(); // caught up with the run
    for (let d = next; d < Math.min(next + PREFETCH, this.liveDay()); d++) this.request(d);
    if (this.runs().every((r) => this.cache.has(key(r, next)))) {
      this.day = next;
      this.show(next);
    }
  }

  private show(day: number): void {
    let changed = false;
    for (const r of this.runs()) {
      const m = this.cache.get(key(r, day));
      if (m && this.shown[r.key] !== m) {
        this.shown[r.key] = m;
        changed = true;
      }
    }
    if (changed) this.version++;
  }

  /** Fetch a day for every run if needed. While the user drags the slider only one request per
   * run is in flight; when it lands, the newest wanted day is fetched next. */
  private request(day: number): void {
    this.show(day);
    for (const r of this.runs()) {
      const k = key(r, day);
      if (this.cache.has(k) || this.inflight.has(k)) continue;
      const busy = [...this.inflight].some((x) => x.startsWith(`${r.simId}:`));
      if (busy && !this.playing) continue;
      this.inflight.add(k);
      this.fetcher(appUrl(`/api/sim/map?day=${day}&run=${r.key}`))
        .then((buf) => {
          const frame = new Float32Array(buf);
          this.cache.set(k, frame);
          while (this.cache.size > CACHE_LIMIT) this.cache.delete(this.cache.keys().next().value!);
          // Scrubbing: draw each frame as it lands (requests go one at a time, so it is the
          // newest asked for), giving feedback while the wanted day is still on its way.
          if (!this.playing && this.day !== null) {
            this.shown[r.key] = frame;
            this.version++;
          }
        })
        .catch(() => {
          /* the run ended or was replaced; the map keeps its last frame */
        })
        .finally(() => {
          this.inflight.delete(k);
          if (this.day === null) return;
          if (this.day === day) this.show(day);
          else if (!this.playing) this.request(this.day);
        });
    }
  }

  private loadPeaks(): void {
    for (const r of this.runs()) {
      this.fetcher(appUrl(`/api/sim/map/peaks?run=${r.key}`))
        .then((buf) => {
          const body = JSON.parse(new TextDecoder().decode(buf)) as { peaks: Record<string, number> };
          this.peaks = { ...this.peaks, [r.key]: body.peaks };
        })
        .catch(() => {});
    }
  }
}

function key(r: RunState, day: number): string {
  return `${r.simId}:${day}`;
}

export const timeline = new Timeline();
