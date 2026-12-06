/** Simulation state shared by all components (Svelte 5 runes). Large arrays are kept
 * non-reactive and signalled through version counters to avoid deep proxies.
 *
 * Session-level state (clock, status, speed, selection) lives on SimStore. Per-run state lives
 * on RunState: run "a" always, run "b" only in compare mode. Run "a"'s fields are also exposed
 * directly on SimStore (sim.interventions, sim.metrics, ...) so single-run code is unchanged. */

import { api, SimSocket } from "../api";
import { ruleFiredText } from "../rules";
import { appendPoints } from "../series";
import type {
  Columns,
  DerivedStats,
  Frame,
  FrameRun,
  Hello,
  Intervention,
  Meta,
  Point,
  Rule,
  RunInfo,
  Scenario,
  SeedCounty,
  Status,
} from "../types";

export type RunKey = "a" | "b";

export interface Toast {
  id: number;
  kind: "info" | "warn" | "error";
  text: string;
}

let toastId = 0;

export class RunState {
  simId = $state<string | null>(null);
  label = $state("");
  branchedAt = $state<number | null>(null);
  scenario = $state.raw<Scenario | null>(null);
  resolvedSeed = $state<number | null>(null);
  seedCounty = $state.raw<SeedCounty | null>(null);
  derivedStats = $state.raw<DerivedStats | null>(null);
  interventions = $state.raw<Intervention[]>([]);
  rules = $state.raw<Rule[]>([]);
  outbreakOver = $state(false);

  national: Columns = {};
  selection: Columns = {};
  metrics: Float32Array | null = null;
  latestStates: Record<string, Point> = {};
  nationalVersion = $state(0);
  selectionVersion = $state(0);
  metricsVersion = $state(0);

  constructor(readonly key: RunKey) {}

  applyInfo(h: Partial<RunInfo>): void {
    this.simId = h.simId ?? null;
    this.label = h.label ?? "";
    this.branchedAt = h.branchedAt ?? null;
    this.scenario = h.scenario ?? null;
    this.resolvedSeed = h.resolvedSeed ?? null;
    this.seedCounty = h.seedCounty ?? null;
    this.derivedStats = h.derivedStats ?? null;
    this.interventions = h.interventions ?? [];
    this.rules = h.rules ?? [];
    this.outbreakOver = h.outbreakOver ?? false;
  }

  clearData(): void {
    this.national = {};
    this.selection = {};
    this.metrics = null;
    this.latestStates = {};
    this.nationalVersion++;
    this.selectionVersion++;
    this.metricsVersion++;
  }

  setHistory(national: Columns | undefined, selection: Columns | undefined, selectionMatches: boolean): void {
    this.national = national ?? {};
    this.nationalVersion++;
    if (selectionMatches) {
      this.selection = selection ?? {};
      this.selectionVersion++;
    }
  }

  setSelection(series: Columns | undefined): void {
    this.selection = series ?? {};
    this.selectionVersion++;
  }

  applyFramePart(part: FrameRun, selectionMatches: boolean): void {
    this.outbreakOver = part.outbreakOver;
    if (appendPoints(this.national, part.nationalPoints)) this.nationalVersion++;
    if (selectionMatches && appendPoints(this.selection, part.selectionPoints)) this.selectionVersion++;
    this.latestStates = part.states;
  }

  setMetrics(m: Float32Array): void {
    this.metrics = m;
    this.metricsVersion++;
  }

  upsertIntervention(rec: Intervention): void {
    const rest = this.interventions.filter((r) => r.id !== rec.id);
    this.interventions = [...rest, rec].sort((x, y) => x.startedTick - y.startedTick);
  }

  /** Series for the charts: national, or the selected state/county. */
  columns(selectionScope: string): Columns {
    return selectionScope === "national" ? this.national : this.selection;
  }
}

export class SimStore {
  meta = $state.raw<Meta | null>(null);
  connection = $state<"connecting" | "open" | "closed">("connecting");
  status = $state<Status>("idle");
  day = $state(0);
  date = $state("");
  speed = $state(2);
  maxDays = $state(1825);
  toasts = $state<Toast[]>([]);
  helloReceived = $state(false);
  selectionScope = $state("national");
  /** True while two runs are being compared. */
  compare = $state(false);

  readonly a = new RunState("a");
  private readonly bRun = new RunState("b");
  private expectRuns = 1; // how many runs the next binary metrics message holds

  socket: SimSocket | null = null;

  /** Run "b" in compare mode, otherwise null. */
  get b(): RunState | null {
    return this.compare ? this.bRun : null;
  }

  /** The runs being shown: [a] or [a, b]. */
  get runs(): RunState[] {
    return this.compare ? [this.a, this.bRun] : [this.a];
  }

  run(key: RunKey): RunState {
    return key === "b" ? this.bRun : this.a;
  }

  // Run "a" under the original single-run names.
  get simId() { return this.a.simId; }
  get scenario() { return this.a.scenario; }
  get resolvedSeed() { return this.a.resolvedSeed; }
  get seedCounty() { return this.a.seedCounty; }
  get derivedStats() { return this.a.derivedStats; }
  get interventions() { return this.a.interventions; }
  get outbreakOver() { return this.a.outbreakOver; }
  get national() { return this.a.national; }
  get selection() { return this.a.selection; }
  get metrics() { return this.a.metrics; }
  get latestStates() { return this.a.latestStates; }
  get nationalVersion() { return this.a.nationalVersion; }
  get selectionVersion() { return this.a.selectionVersion; }
  get metricsVersion() { return this.a.metricsVersion; }

  /** True once every shown run's outbreak is over. */
  get allOutbreaksOver(): boolean {
    return this.runs.every((r) => r.outbreakOver);
  }

  start(): void {
    this.socket = new SimSocket({
      onMessage: (m) => this.handleMessage(m),
      onMetrics: (m) => this.handleMetrics(m),
      onStatus: (s) => (this.connection = s),
    });
    this.socket.connect();
  }

  async loadMeta(): Promise<void> {
    this.meta = await api.get<Meta>("/api/meta");
  }

  /** Show a toast. With a `key`, a visible toast with the same key is updated in place (and its
   * time extended) instead of adding another. */
  toast(text: string, kind: Toast["kind"] = "info", ms = 5000, key?: string): void {
    const prev = key ? this.keyedToasts.get(key) : undefined;
    if (prev && this.toasts.some((x) => x.id === prev.id)) {
      clearTimeout(prev.timer);
      this.toasts = this.toasts.map((x) => (x.id === prev.id ? { ...x, kind, text } : x));
      prev.timer = setTimeout(() => this.dropToast(prev.id, key), ms);
      return;
    }
    const t = { id: ++toastId, kind, text };
    this.toasts = [...this.toasts, t];
    const timer = setTimeout(() => this.dropToast(t.id, key), ms);
    if (key) this.keyedToasts.set(key, { id: t.id, timer });
  }

  private dropToast(id: number, key?: string): void {
    this.toasts = this.toasts.filter((x) => x.id !== id);
    if (key && this.keyedToasts.get(key)?.id === id) {
      this.keyedToasts.delete(key);
      this.ruleNews.delete(key);
    }
  }

  private keyedToasts = new Map<string, { id: number; timer: ReturnType<typeof setTimeout> }>();
  /** What a rule has done while its toast is showing, so one toast sums up a burst of activity. */
  private ruleNews = new Map<string, { started: string[]; ended: string[]; first: number; last: number }>();

  select(scope: string): void {
    if (scope === this.selectionScope) return;
    this.selectionScope = scope;
    for (const r of [this.a, this.bRun]) {
      r.selection = {};
      r.selectionVersion++;
    }
    this.socket?.select(scope);
  }

  /** Query string for per-run REST calls ("" for run "a"). */
  runQuery(key: RunKey): string {
    return key === "b" ? "?run=b" : "";
  }

  handleMetrics(m: Float32Array): void {
    if (this.expectRuns === 2 && this.compare) {
      const half = m.length / 2;
      this.a.setMetrics(m.subarray(0, half));
      this.bRun.setMetrics(m.subarray(half));
    } else {
      this.a.setMetrics(m);
    }
  }

  handleMessage(msg: Record<string, unknown> & { type: string }): void {
    switch (msg.type) {
      case "hello":
        this.applyHello(msg as unknown as Hello);
        break;
      case "history": {
        const matches = msg.selectionScope === this.selectionScope;
        this.a.setHistory(msg.national as Columns, msg.selection as Columns, matches);
        const b = msg.b as { national?: Columns; selection?: Columns } | undefined;
        if (b && this.compare) this.bRun.setHistory(b.national, b.selection, matches);
        break;
      }
      case "selection":
        if (msg.scope === this.selectionScope) {
          this.a.setSelection(msg.series as Columns);
          const b = msg.b as { series?: Columns } | undefined;
          if (b && this.compare) this.bRun.setSelection(b.series);
        }
        break;
      case "frame":
        this.applyFrame(msg as unknown as Frame);
        break;
      case "event":
        this.applyEvent(msg);
        break;
    }
  }

  private applyHello(h: Hello): void {
    this.helloReceived = true;
    this.status = h.status;
    this.day = h.day;
    this.date = h.date ?? "";
    this.speed = h.speed;
    this.maxDays = h.maxDays ?? 1825;
    this.a.applyInfo(h);
    if (h.b) {
      this.compare = true;
      this.bRun.applyInfo(h.b);
    } else {
      this.compare = false;
      this.bRun.applyInfo({});
      this.bRun.clearData();
    }
    if (!h.simId) this.a.clearData();
  }

  private applyFrame(f: Frame): void {
    this.status = f.status;
    this.day = f.day;
    this.speed = f.ticksPerSecond;
    this.expectRuns = f.runs ?? 1;
    const last = f.nationalPoints[f.nationalPoints.length - 1];
    if (last) this.date = last.date as string;
    const matches = f.selectionScope === this.selectionScope && this.selectionScope !== "national";
    this.a.applyFramePart(f, matches);
    if (f.b && this.compare) this.bRun.applyFramePart({ ...f.b, selectionScope: f.selectionScope }, matches);
  }

  private applyEvent(e: Record<string, unknown>): void {
    const kind = e.event as string;
    const run = this.run((e.run as RunKey) ?? "a");
    const prefix = this.compare && e.run ? `${run.label || run.key.toUpperCase()}: ` : "";
    if (kind === "intervention_started" || kind === "intervention_ended") {
      run.upsertIntervention(e.intervention as Intervention);
    } else if (kind === "rules") {
      run.rules = e.rules as Rule[];
    } else if (kind === "rule_fired") {
      const rule = run.rules.find((r) => r.id === e.ruleId);
      if (!this.meta || !rule) return;
      const key = `rule:${run.key}:${rule.id}`;
      const day = e.day as number;
      const n = this.ruleNews.get(key) ?? { started: [], ended: [], first: day, last: day };
      const add = (list: string[], units: string[]) => units.forEach((u) => list.includes(u) || list.push(u));
      add(n.started, e.started as string[]);
      add(n.ended, e.ended as string[]);
      n.last = day;
      this.ruleNews.set(key, n);
      this.toast(`${prefix}${ruleFiredText(rule, n.started, n.ended, [n.first, n.last], this.meta)}`, "info", 7000, key);
    } else if (kind === "status") {
      this.status = e.status as Status;
    } else if (kind === "speed") {
      this.speed = e.ticksPerSecond as number;
    } else if (kind === "outbreak_ended") {
      run.outbreakOver = true;
      const tail = this.allOutbreaksOver ? " Paused; you can keep stepping." : "";
      this.toast(`${prefix}Outbreak over on day ${e.day}: no active infections.${tail}`, "info", 8000);
    } else if (kind === "max_days_reached") {
      this.toast(`Reached the maximum of ${this.maxDays} days.`, "info", 8000);
    } else if (kind === "error") {
      this.toast(String(e.message ?? "Server error"), "error", 8000);
    }
  }

  /** Run "a"'s series for the charts: national, or the selected state/county. */
  get selectionColumns(): Columns {
    return this.a.columns(this.selectionScope);
  }
}

export const sim = new SimStore();
