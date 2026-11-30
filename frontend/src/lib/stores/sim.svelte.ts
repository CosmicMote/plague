/** Simulation state shared by all components (Svelte 5 runes). Large arrays are kept
 * non-reactive and signalled through version counters to avoid deep proxies. */

import { api, SimSocket } from "../api";
import { appendPoints } from "../series";
import type {
  Columns,
  DerivedStats,
  Frame,
  Hello,
  Intervention,
  Meta,
  Point,
  Scenario,
  SeedCounty,
  Status,
} from "../types";

export interface Toast {
  id: number;
  kind: "info" | "warn" | "error";
  text: string;
}

let toastId = 0;

export class SimStore {
  meta = $state.raw<Meta | null>(null);
  connection = $state<"connecting" | "open" | "closed">("connecting");
  simId = $state<string | null>(null);
  status = $state<Status>("idle");
  day = $state(0);
  date = $state("");
  speed = $state(2);
  outbreakOver = $state(false);
  maxDays = $state(1825);
  scenario = $state.raw<Scenario | null>(null);
  resolvedSeed = $state<number | null>(null);
  seedCounty = $state.raw<SeedCounty | null>(null);
  derivedStats = $state.raw<DerivedStats | null>(null);
  interventions = $state.raw<Intervention[]>([]);
  toasts = $state<Toast[]>([]);
  helloReceived = $state(false);

  selectionScope = $state("national");
  national: Columns = {};
  selection: Columns = {};
  metrics: Float32Array | null = null;
  latestStates: Record<string, Point> = {};
  nationalVersion = $state(0);
  selectionVersion = $state(0);
  metricsVersion = $state(0);

  socket: SimSocket | null = null;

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

  toast(text: string, kind: Toast["kind"] = "info", ms = 5000): void {
    const t = { id: ++toastId, kind, text };
    this.toasts = [...this.toasts, t];
    setTimeout(() => (this.toasts = this.toasts.filter((x) => x.id !== t.id)), ms);
  }

  select(scope: string): void {
    if (scope === this.selectionScope) return;
    this.selectionScope = scope;
    this.selection = {};
    this.selectionVersion++;
    this.socket?.select(scope);
  }

  handleMetrics(m: Float32Array): void {
    this.metrics = m;
    this.metricsVersion++;
  }

  handleMessage(msg: Record<string, unknown> & { type: string }): void {
    switch (msg.type) {
      case "hello":
        this.applyHello(msg as unknown as Hello);
        break;
      case "history": {
        this.national = (msg.national as Columns) ?? {};
        this.nationalVersion++;
        if (msg.selectionScope === this.selectionScope) {
          this.selection = (msg.selection as Columns) ?? {};
          this.selectionVersion++;
        }
        break;
      }
      case "selection":
        if (msg.scope === this.selectionScope) {
          this.selection = (msg.series as Columns) ?? {};
          this.selectionVersion++;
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
    this.simId = h.simId;
    this.status = h.status;
    this.day = h.day;
    this.date = h.date ?? "";
    this.speed = h.speed;
    this.outbreakOver = h.outbreakOver ?? false;
    this.maxDays = h.maxDays ?? 1825;
    this.scenario = h.scenario ?? null;
    this.resolvedSeed = h.resolvedSeed ?? null;
    this.seedCounty = h.seedCounty ?? null;
    this.derivedStats = h.derivedStats ?? null;
    this.interventions = h.interventions ?? [];
    if (!h.simId) {
      this.national = {};
      this.selection = {};
      this.metrics = null;
      this.latestStates = {};
      this.nationalVersion++;
      this.selectionVersion++;
      this.metricsVersion++;
    }
  }

  private applyFrame(f: Frame): void {
    this.status = f.status;
    this.day = f.day;
    this.speed = f.ticksPerSecond;
    this.outbreakOver = f.outbreakOver;
    const last = f.nationalPoints[f.nationalPoints.length - 1];
    if (last) this.date = last.date as string;
    if (appendPoints(this.national, f.nationalPoints)) this.nationalVersion++;
    if (f.selectionScope === this.selectionScope && this.selectionScope !== "national") {
      if (appendPoints(this.selection, f.selectionPoints)) this.selectionVersion++;
    }
    this.latestStates = f.states;
  }

  private applyEvent(e: Record<string, unknown>): void {
    const kind = e.event as string;
    if (kind === "intervention_started" || kind === "intervention_ended") {
      const rec = e.intervention as Intervention;
      const rest = this.interventions.filter((r) => r.id !== rec.id);
      this.interventions = [...rest, rec].sort((a, b) => a.startedTick - b.startedTick);
    } else if (kind === "status") {
      this.status = e.status as Status;
    } else if (kind === "speed") {
      this.speed = e.ticksPerSecond as number;
    } else if (kind === "outbreak_ended") {
      this.outbreakOver = true;
      this.toast(`Outbreak over on day ${e.day}: no active infections. Paused; you can keep stepping.`, "info", 8000);
    } else if (kind === "max_days_reached") {
      this.toast(`Reached the maximum of ${this.maxDays} days.`, "info", 8000);
    } else if (kind === "error") {
      this.toast(String(e.message ?? "Server error"), "error", 8000);
    }
  }

  /** National series for the charts: the selection is national, or a state/county. */
  get selectionColumns(): Columns {
    return this.selectionScope === "national" ? this.national : this.selection;
  }
}

export const sim = new SimStore();
