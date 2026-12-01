import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Smoke test against the production build served by FastAPI.
// Uses the locally installed Google Chrome by default (no browser download). On a machine
// without Chrome: `npx playwright install chromium` and run with PW_CHANNEL=chromium.
const port = Number(process.env.PLAGUE_E2E_PORT ?? 8799);
const dataDir = mkdtempSync(join(tmpdir(), "plague-e2e-"));
const channel = process.env.PW_CHANNEL ?? "chrome";

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: "list",
  // The server holds one simulation, so tests must not run at the same time.
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1400, height: 900 },
    trace: "retain-on-failure",
    ...(channel === "chromium" ? {} : { channel }),
  },
  webServer: {
    command: `cd .. && PLAGUE_PORT=${port} PLAGUE_DATA_DIR=${dataDir} PLAGUE_LOG_LEVEL=warning uv run python -m plague.main`,
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
