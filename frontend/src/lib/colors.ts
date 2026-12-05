/** Colour-blind-safe map colour ramps and value -> colour mapping. */

// Viridis: perceptually uniform; used for immune fraction, where high is good news.
const VIRIDIS_STOPS = [
  "#440154", "#482878", "#3e4989", "#31688e", "#26828e",
  "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725",
];

// Severity: ColorBrewer YlOrRd, trimmed. The near-white first stop is dropped so low values don't
// read as zero (grey) on the light map, and the near-black last stop is dropped so the worst
// counties don't vanish into the dark-mode background. Lightness falls monotonically, so the
// order survives colour-blindness and greyscale.
const SEVERITY_STOPS = ["#ffeda0", "#fed976", "#feb24c", "#fd8d3c", "#fc4e2a", "#e31a1c", "#bd0026"];

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function buildLut(stops: string[], size = 256): Uint8Array {
  const rgb = stops.map(hexToRgb);
  const lut = new Uint8Array(size * 3);
  for (let i = 0; i < size; i++) {
    const t = (i / (size - 1)) * (rgb.length - 1);
    const k = Math.min(Math.floor(t), rgb.length - 2);
    const f = t - k;
    for (let c = 0; c < 3; c++) lut[i * 3 + c] = Math.round(rgb[k][c] * (1 - f) + rgb[k + 1][c] * f);
  }
  return lut;
}

export interface Ramp {
  lut: Uint8Array; // 256 RGB triples
  css: string; // CSS gradient for the legend
}

function ramp(stops: string[]): Ramp {
  return { lut: buildLut(stops), css: `linear-gradient(to right, ${stops.join(", ")})` };
}

export const RAMPS = { viridis: ramp(VIRIDIS_STOPS), severity: ramp(SEVERITY_STOPS) };

/** Immune fraction (good when high) uses viridis; the harm metrics use the red-topped severity ramp. */
export function rampForMetric(metric: string): Ramp {
  return metric === "immune_fraction" ? RAMPS.viridis : RAMPS.severity;
}
type RGBA = [number, number, number, number];

/** Non-data map colours per theme (the data ramps are the same in both). */
export interface MapPalette {
  zero: RGBA; // fill for counties with a zero value
  countyLine: [number, number, number]; // county borders; alpha depends on zoom
  stateLine: RGBA;
  selected: RGBA; // outline of the selected state/county
  seed: RGBA; // outline of the seed county (blue, so it stands out on the yellow-red ramp)
  labelFg: RGBA;
  labelBg: RGBA;
}

export const MAP_PALETTE: Record<"light" | "dark", MapPalette> = {
  light: {
    zero: [226, 228, 232, 255],
    countyLine: [255, 255, 255],
    stateLine: [250, 250, 250, 220],
    selected: [0, 0, 0, 255],
    seed: [0, 114, 178, 255],
    labelFg: [20, 20, 20, 255],
    labelBg: [255, 255, 255, 220],
  },
  dark: {
    zero: [46, 52, 61, 255],
    countyLine: [17, 20, 24],
    stateLine: [12, 14, 18, 230],
    selected: [255, 255, 255, 255],
    seed: [86, 180, 233, 255],
    labelFg: [230, 233, 238, 255],
    labelBg: [35, 41, 50, 230],
  },
};

export const ZERO_COLOR: RGBA = MAP_PALETTE.light.zero;

export type ScaleType = "linear" | "log";

/** Map a value to [0, 1] given the scale and range maximum. */
export function normalize(v: number, max: number, scale: ScaleType): number {
  if (!(v > 0) || !(max > 0)) return 0;
  const t = scale === "log" ? Math.log10(1 + v) / Math.log10(1 + max) : v / max;
  return Math.min(1, Math.max(0, t));
}

export function colorFor(v: number, max: number, scale: ScaleType, ramp: Ramp, zero: RGBA = ZERO_COLOR): RGBA {
  if (!(v > 0)) return zero;
  const i = Math.round(normalize(v, max, scale) * 255);
  return [ramp.lut[i * 3], ramp.lut[i * 3 + 1], ramp.lut[i * 3 + 2], 255];
}

/** Robust auto-range: 99th percentile of positive values (so one hot county does not wash out the map). */
export function autoMax(values: Float32Array | null): number {
  if (!values) return 1;
  const pos: number[] = [];
  for (const v of values) if (v > 0) pos.push(v);
  if (!pos.length) return 1;
  pos.sort((a, b) => a - b);
  return pos[Math.min(pos.length - 1, Math.floor(pos.length * 0.99))] || 1;
}

// ------------------------------------------------------------------ age groups

/** One colour per age group, youngest first. Age is ordered, so this is a single-hue (blue) ramp
 * with monotone lightness rather than categorical hues: the order reads from the colour. On the
 * dark theme the ramp runs the other way (oldest = brightest) so the oldest groups, which carry
 * most of the severe outcomes, keep the most contrast in both themes. Both ramps pass the dataviz
 * ordinal checks (monotone L, visible steps, lightest step >= 2:1 against the panel). */
export const AGE_COLORS: Record<"light" | "dark", string[]> = {
  light: ["#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"],
  dark: ["#1b64be", "#257de0", "#519ced", "#84b9f3", "#b6d5f8"],
};

/** Chart background per theme (the --bg token): the gap drawn between stacked age bands. */
export const CHART_SURFACE: Record<"light" | "dark", string> = { light: "#ffffff", dark: "#15191f" };

// ------------------------------------------------------------------ compare mode

/** Run colours for compare mode (Okabe-Ito; lighter variants on dark backgrounds). */
export const RUN_COLORS: Record<"light" | "dark", { a: string; b: string }> = {
  light: { a: "#0072B2", b: "#D55E00" },
  dark: { a: "#56B4E9", b: "#E69F00" },
};

// Δ map (B − A): blue = B better, red = B worse; colour-blind-safe blue/red (ColorBrewer RdBu).
// The midpoint matches the theme so "no difference" recedes into the background.
const DIVERGING_STOPS = {
  light: ["#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f2f2f2", "#fddbc7", "#f4a582", "#d6604d", "#b2182b"],
  dark: ["#6aaed6", "#3f7fb5", "#2c557d", "#2b3a4c", "#3a3f47", "#4f3132", "#7d3434", "#b8453a", "#ef6a55"],
};
export const DIVERGING: Record<"light" | "dark", Ramp> = {
  light: ramp(DIVERGING_STOPS.light),
  dark: ramp(DIVERGING_STOPS.dark),
};

/** Metrics where a higher value is good news (so B − A > 0 means B is better). */
export function higherIsBetter(metric: string): boolean {
  return metric === "immune_fraction";
}

/** Colour for a "how much worse is B" value w (> 0: B worse). Both runs zero → zero colour. */
export function deltaColorFor(worse: number, bothZero: boolean, max: number, scale: ScaleType, ramp: Ramp, zero: RGBA): RGBA {
  if (bothZero || !Number.isFinite(worse)) return zero;
  const t = Math.sign(worse) * normalize(Math.abs(worse), max, scale); // -1..1
  const i = Math.round((0.5 + 0.5 * t) * 255);
  return [ramp.lut[i * 3], ramp.lut[i * 3 + 1], ramp.lut[i * 3 + 2], 255];
}
