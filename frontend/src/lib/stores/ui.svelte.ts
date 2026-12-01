import type { ScaleType } from "../colors";
import type { RunKey } from "./sim.svelte";

export interface MapViewState {
  target: [number, number, number];
  zoom: number;
}

export class UiStore {
  view = $state<"setup" | "main">("setup");
  tab = $state<"charts" | "interventions">("charts");
  metric = $state("active_per_100k");
  scale = $state<ScaleType>("log");
  rangeMode = $state<"auto" | "fixed">("auto");
  hoveredCounty = $state<number | null>(null);
  banner = $state<string | null>(null);
  editingIntervention = $state<string | null>(null);

  // Compare mode
  /** Which run the Interventions tab acts on. */
  interventionRun = $state<RunKey>("a");
  /** "auto": two maps side by side when there is room, otherwise one map with a switch. */
  mapLayout = $state<"auto" | "split" | "single">("auto");
  /** What the single map shows in compare mode. */
  mapShow = $state<"a" | "b" | "delta">("a");
  /** Shared pan/zoom for linked maps; `source` is the map that last moved. */
  linkedView = $state.raw<{ view: MapViewState; source: string } | null>(null);
}

export const ui = new UiStore();
