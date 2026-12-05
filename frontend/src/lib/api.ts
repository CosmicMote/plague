/** REST + WebSocket client. The snake_case <-> camelCase conversion happens only here. */

import { snakeToCamel, toCamel, toSnake } from "./case";
import type { ApiErrorBody } from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  fields: Record<string, string>;
  constructor(status: number, body: ApiErrorBody) {
    super(body.message);
    this.status = status;
    this.code = body.code;
    this.fields = body.fields ?? {};
  }
}

/**
 * The URL prefix the app is served under: "" at the root, or e.g. "/plague" behind a reverse
 * proxy. Taken from the <base href> the server injects into index.html (PLAGUE_BASE_PATH); with
 * no <base> (the Vite dev server) the page is at "/" and this is "".
 */
export function basePath(): string {
  return new URL(document.baseURI).pathname.replace(/\/+$/, "");
}

/** An absolute app path such as "/api/meta", placed under the base path. */
export function appUrl(path: string): string {
  return `${basePath()}${path}`;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(appUrl(path), {
      method,
      headers: body === undefined ? {} : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(toSnake(body)),
    });
  } catch (e) {
    throw new ApiError(0, { code: "network", message: `Network error: ${(e as Error).message}` });
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const err = data?.error ?? { code: "http_error", message: `${res.status} ${res.statusText}` };
    // Field paths in errors are snake_case dotted paths; convert each segment.
    const fields: Record<string, string> = {};
    for (const [k, v] of Object.entries((err.fields ?? {}) as Record<string, string>)) {
      fields[k.split(".").map(snakeToCamel).join(".")] = v;
    }
    throw new ApiError(res.status, { ...err, fields });
  }
  return toCamel<T>(data);
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};

export type WsHandlers = {
  onMessage: (msg: Record<string, unknown> & { type: string }) => void;
  onMetrics: (metrics: Float32Array) => void;
  onStatus: (status: "connecting" | "open" | "closed") => void;
};

/**
 * WebSocket with automatic reconnect. On (re)connect the server sends hello + history, so the
 * client resyncs fully. Binary messages are the county metrics (metric-major float32,
 * little-endian; all supported browsers/platforms are little-endian).
 */
export class SimSocket {
  private ws: WebSocket | null = null;
  private retry = 0;
  private stopped = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private scope = "national";

  constructor(private handlers: WsHandlers) {}

  connect(): void {
    this.stopped = false;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.handlers.onStatus("connecting");
    const ws = new WebSocket(`${proto}://${location.host}${appUrl("/ws/sim")}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.handlers.onStatus("open");
      if (this.scope !== "national") this.select(this.scope);
    };
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        this.handlers.onMessage(toCamel(JSON.parse(ev.data)));
      } else {
        this.handlers.onMetrics(new Float32Array(ev.data as ArrayBuffer));
      }
    };
    ws.onclose = () => {
      this.handlers.onStatus("closed");
      if (this.stopped) return;
      const delay = Math.min(10000, 500 * 2 ** this.retry++);
      this.timer = setTimeout(() => this.connect(), delay);
    };
  }

  select(scope: string): void {
    this.scope = scope;
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "select", scope }));
    }
  }

  close(): void {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.ws?.close();
  }
}
