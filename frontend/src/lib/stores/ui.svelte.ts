import type { ScaleType } from "../colors";

export class UiStore {
  view = $state<"setup" | "main">("setup");
  tab = $state<"charts" | "interventions">("charts");
  metric = $state("active_per_100k");
  scale = $state<ScaleType>("log");
  rangeMode = $state<"auto" | "fixed">("auto");
  hoveredCounty = $state<number | null>(null);
  banner = $state<string | null>(null);
  editingIntervention = $state<string | null>(null);
}

export const ui = new UiStore();
