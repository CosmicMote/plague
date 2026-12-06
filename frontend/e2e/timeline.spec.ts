import { expect, test, type Page } from "@playwright/test";

// Set PLAGUE_E2E_SHOTS=<dir> to save screenshots of the timeline for a visual check.
const shots = process.env.PLAGUE_E2E_SHOTS;

async function currentDay(page: Page): Promise<number> {
  return Number((await page.locator(".daynum").innerText()).replace(/\D+/g, ""));
}

test.beforeEach(async ({ request }) => {
  await request.delete("/api/sim");
});

test("scrub the map to a past day, replay the run, and return to live", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Preset (illustrative)").selectOption("covidLike");
  await page.getByLabel("Seed", { exact: true }).fill("4242");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator(".daynum")).toHaveText("Day 0");
  await page.getByLabel("Speed").selectOption("50");
  await page.getByRole("button", { name: /Play/ }).click();
  await expect.poll(() => currentDay(page), { timeout: 30_000 }).toBeGreaterThan(120);
  await page.getByRole("button", { name: /Pause/ }).click();
  await expect(page.locator(".badge")).toContainText("Paused");
  const last = await currentDay(page);

  const bar = page.getByRole("group", { name: "Map timeline" });
  await expect(bar).toContainText(`Live · day ${last}`);
  if (shots) await page.locator(".area").screenshot({ path: `${shots}/timeline-live.png` });

  // Scrub back: the map fetches that day's county metrics.
  const fetched = page.waitForResponse((r) => r.url().includes("/api/sim/map?day=100&run=a") && r.status() === 200);
  await page.getByLabel("Day shown on the map").fill("100");
  await fetched;
  await expect(bar).toContainText("Replay · day 100");
  await expect(page.locator(".daynum")).toHaveText(`Day ${last}`); // the run itself is unchanged
  if (shots) {
    await page.waitForTimeout(300);
    await page.locator(".area").screenshot({ path: `${shots}/timeline-day100.png` });
  }

  // Replay from day 100 at the fastest rate; it ends by returning to live.
  await page.getByLabel("Replay rate").selectOption("40");
  await page.getByRole("button", { name: /Resume/ }).click();
  await expect(bar).toContainText(/Replay · day 1[1-9]\d/);
  await expect(bar).toContainText(`Live · day ${last}`, { timeout: 20_000 });

  // Back to a past day, then the Live button.
  await page.getByLabel("Day shown on the map").fill("30");
  await expect(bar).toContainText("Replay · day 30");
  await bar.getByRole("button", { name: "Live" }).click();
  await expect(bar).toContainText(`Live · day ${last}`);
});
