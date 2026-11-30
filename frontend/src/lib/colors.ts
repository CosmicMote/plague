/** Perceptually uniform, colour-blind-safe scale (viridis) and value -> colour mapping. */

const VIRIDIS_STOPS = [
  "#440154", "#482878", "#3e4989", "#31688e", "#26828e",
  "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725",
];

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

export const VIRIDIS = buildLut(VIRIDIS_STOPS);
type RGBA = [number, number, number, number];

/** Non-data map colours per theme (the viridis ramp itself is the same in both). */
export interface MapPalette {
  zero: RGBA; // fill for counties with a zero value
  countyLine: [number, number, number]; // county borders; alpha depends on zoom
  stateLine: RGBA;
  selected: RGBA; // outline of the selected state/county
  labelFg: RGBA;
  labelBg: RGBA;
}

export const MAP_PALETTE: Record<"light" | "dark", MapPalette> = {
  light: {
    zero: [226, 228, 232, 255],
    countyLine: [255, 255, 255],
    stateLine: [250, 250, 250, 220],
    selected: [0, 0, 0, 255],
    labelFg: [20, 20, 20, 255],
    labelBg: [255, 255, 255, 220],
  },
  dark: {
    zero: [46, 52, 61, 255],
    countyLine: [17, 20, 24],
    stateLine: [12, 14, 18, 230],
    selected: [255, 255, 255, 255],
    labelFg: [230, 233, 238, 255],
    labelBg: [35, 41, 50, 230],
  },
};

export const ZERO_COLOR: RGBA = MAP_PALETTE.light.zero;
export const VIRIDIS_CSS = `linear-gradient(to right, ${VIRIDIS_STOPS.join(", ")})`;

export type ScaleType = "linear" | "log";

/** Map a value to [0, 1] given the scale and range maximum. */
export function normalize(v: number, max: number, scale: ScaleType): number {
  if (!(v > 0) || !(max > 0)) return 0;
  const t = scale === "log" ? Math.log10(1 + v) / Math.log10(1 + max) : v / max;
  return Math.min(1, Math.max(0, t));
}

export function colorFor(v: number, max: number, scale: ScaleType, zero: RGBA = ZERO_COLOR): RGBA {
  if (!(v > 0)) return zero;
  const i = Math.round(normalize(v, max, scale) * 255);
  return [VIRIDIS[i * 3], VIRIDIS[i * 3 + 1], VIRIDIS[i * 3 + 2], 255];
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
