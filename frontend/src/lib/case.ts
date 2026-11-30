/**
 * snake_case <-> camelCase at the API boundary (the only place keys are converted).
 *
 * Only `_` followed by a lowercase letter is folded, so keys like `doses_per_100k_per_day`
 * become `dosesPer_100kPerDay` and convert back losslessly. Keys without underscores (FIPS
 * codes, compartment names such as `Ia`) are left alone in both directions.
 */

export function snakeToCamel(key: string): string {
  return key.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());
}

export function camelToSnake(key: string): string {
  return key.replace(/([a-z0-9])([A-Z])/g, (_, a: string, b: string) => `${a}_${b.toLowerCase()}`);
}

function convert(value: unknown, fn: (k: string) => string): unknown {
  if (Array.isArray(value)) return value.map((v) => convert(v, fn));
  if (value !== null && typeof value === "object" && !ArrayBuffer.isView(value)) {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) out[fn(k)] = convert(v, fn);
    return out;
  }
  return value;
}

export function toCamel<T = unknown>(value: unknown): T {
  return convert(value, snakeToCamel) as T;
}

export function toSnake<T = unknown>(value: unknown): T {
  return convert(value, camelToSnake) as T;
}
