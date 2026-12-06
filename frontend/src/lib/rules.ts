/** Automatic intervention rules: plain-language descriptions, status summaries and form defaults. */

import { snakeToCamel } from "./case";
import type { Meta, Rule, RuleMetric } from "./types";

/** Suggested start thresholds per metric (illustrative), in the metric's own unit. */
export const SUGGESTED_START: Record<string, number> = {
  hospitalized_per_100k: 20,
  hospital_occupancy: 0.8,
  new_hospitalizations_per_100k: 2,
  new_infections_per_100k: 50,
  new_deaths_per_100k: 0.3,
  active_per_100k: 500,
};

export function metricInfo(meta: Meta, metric: string): RuleMetric {
  return meta.ruleMetrics[snakeToCamel(metric)] ?? { label: metric, unit: "" };
}

/** Fraction metrics (hospital occupancy) are entered and shown as percentages. */
export function isFraction(meta: Meta, metric: string): boolean {
  return metricInfo(meta, metric).unit.startsWith("fraction");
}

export function fmtThreshold(meta: Meta, metric: string, v: number): string {
  if (isFraction(meta, metric)) return `${+(v * 100).toFixed(1)}% of beds`;
  return `${+v.toPrecision(3)} ${metricInfo(meta, metric).unit}`;
}

export function scopeText(meta: Meta, scope: string): string {
  if (scope === "national") return "nationally";
  if (scope === "each_state") return "in each state separately";
  return `in ${meta.states.find((s) => `state:${s.fips}` === scope)?.name ?? scope}`;
}

function interventionLabel(meta: Meta, type: string): string {
  return meta.interventionCatalog[snakeToCamel(type)]?.label ?? type;
}

/** E.g. "Social distancing / lockdown in each state separately. Starts when hospitalized rises
 * above 20 per 100k; ends when it falls below 5 per 100k; repeats." */
export function describeRule(rule: Rule, meta: Meta): string {
  const what = `${interventionLabel(meta, rule.type)} ${scopeText(meta, rule.scope)}.`;
  const start =
    rule.startDay !== null
      ? `Starts on day ${rule.startDay}`
      : `Starts when ${metricInfo(meta, rule.startMetric!).label.toLowerCase()} rises above ${fmtThreshold(meta, rule.startMetric!, rule.startAbove!)}`;
  let end = "runs until you end it";
  if (rule.endAfterDays !== null) end = `ends after ${rule.endAfterDays} days`;
  else if (rule.endMetric !== null) {
    const same = rule.endMetric === rule.startMetric;
    const subject = same ? "it" : metricInfo(meta, rule.endMetric).label.toLowerCase();
    end = `ends when ${subject} falls below ${fmtThreshold(meta, rule.endMetric, rule.endBelow!)}`;
  }
  return `${what} ${start}; ${end}${rule.repeat ? "; repeats" : ""}.`;
}

function stateAbbrs(meta: Meta, fips: string[]): string {
  const abbr = fips.map((f) => meta.states.find((s) => s.fips === f)?.abbr ?? f);
  return abbr.length > 6 ? `${abbr.slice(0, 6).join(", ")} +${abbr.length - 6}` : abbr.join(", ");
}

/** Where the rule stands now, e.g. "Active since day 41" or "Active in 3 states (TX, CA, NY)". */
export function ruleStatus(rule: Rule, meta: Meta): { text: string; active: boolean } {
  const units = Object.entries(rule.units);
  const active = units.filter(([, u]) => u.status === "active");
  const waiting = units.find(([, u]) => u.status === "armed" && u.waiting);
  const fired = units.reduce((n, [, u]) => n + u.fired, 0);
  if (rule.scope !== "each_state") {
    const [, u] = units[0];
    const times = rule.repeat && u.fired > 1 ? ` (started ${u.fired} times)` : "";
    if (u.status === "active") return { text: `Active since day ${u.since}${times}`, active: true };
    if (u.status === "done") return { text: u.fired ? `Finished${times}` : "Stopped", active: false };
    if (u.waiting) return { text: `Due, waiting: ${u.waiting}`, active: false };
    return { text: rule.startDay !== null ? `Starts on day ${rule.startDay}` : `Watching${fired ? `; started ${u.fired} times so far` : ""}`, active: false };
  }
  const parts: string[] = [];
  if (active.length) parts.push(`Active in ${active.length} state${active.length > 1 ? "s" : ""} (${stateAbbrs(meta, active.map(([f]) => f))})`);
  else parts.push("Not active in any state");
  const done = units.filter(([, u]) => u.status === "done").length;
  if (done) parts.push(`finished in ${done}`);
  if (fired) parts.push(`started ${fired} time${fired > 1 ? "s" : ""} in all`);
  if (waiting) parts.push(`waiting: ${waiting[1].waiting}`);
  return { text: parts.join(" · "), active: active.length > 0 };
}

/** Toast text when a rule starts or ends interventions on a step. */
export function ruleFiredText(rule: Rule, started: string[], ended: string[], day: number | [number, number], meta: Meta): string {
  const [first, last] = typeof day === "number" ? [day, day] : day;
  const name = rule.label || interventionLabel(meta, rule.type);
  const where = (units: string[]) => (units.length === 1 && units[0] === "national" ? "nationally" : `in ${stateAbbrs(meta, units)}`);
  const parts: string[] = [];
  if (started.length) parts.push(`started ${where(started)}`);
  if (ended.length) parts.push(`ended ${where(ended)}`);
  return `Rule “${name}” ${parts.join(", ")} ${first === last ? `on day ${first}` : `on days ${first}–${last}`}.`;
}
