import { expect, test, type Page } from "@playwright/test";

async function currentDay(page: Page): Promise<number> {
  const text = await page.locator(".daynum").innerText();
  return Number(text.replace(/\D+/g, ""));
}

// Each test starts from the setup screen: discard any run left by an earlier test.
test.beforeEach(async ({ request }) => {
  await request.delete("/api/sim");
});

test("start a preset, play, pause, apply and end an intervention", async ({ page }) => {
  await page.goto("/");

  // Scenario setup: choose a preset and start.
  await expect(page.getByRole("heading", { name: "Plague — outbreak simulator" })).toBeVisible();
  await expect(page.getByText("not a forecast").first()).toBeVisible();
  await page.getByLabel("Preset (illustrative)").selectOption("covidLike");
  await expect(page.locator("#pathogen\\.r0")).toHaveValue("2.8");
  await page.getByLabel("Seed", { exact: true }).fill("4242");
  await page.getByRole("button", { name: "Start", exact: true }).click();

  // Main view paused at day 0 with the seed shown.
  await expect(page.locator(".daynum")).toHaveText("Day 0");
  await expect(page.locator(".seed")).toContainText("4242");
  await expect(page.locator(".map canvas")).toBeVisible();

  // Play at 20 days/s and watch the day advance and the charts/map receive data.
  await page.getByLabel("Speed").selectOption("20");
  await page.getByRole("button", { name: /Play/ }).click();
  await expect.poll(() => currentDay(page), { timeout: 20_000 }).toBeGreaterThan(30);
  await expect(page.locator(".status")).toContainText("Active");
  await expect(page.locator(".u-wrap").first()).toBeVisible();
  const legendMax = await page.locator(".legend .tickrow span").last().innerText();
  expect(legendMax).not.toBe("");

  // Pause; the day stops advancing.
  await page.getByRole("button", { name: /Pause/ }).click();
  await expect(page.locator(".badge")).toContainText("Paused");
  const pausedDay = await currentDay(page);

  // Apply national distancing from the Interventions tab.
  await page.getByRole("tab", { name: /Interventions/ }).click();
  await page.locator("#card-distancing").getByRole("button", { name: "Start" }).click();
  await expect(page.getByText(/takes effect on day/)).toBeVisible();
  await expect(page.getByText("Active interventions (1)")).toBeVisible();

  // Step one day.
  await page.getByRole("button", { name: /Step/ }).click();
  await expect.poll(() => currentDay(page)).toBe(pausedDay + 1);

  // End the intervention; it moves to History.
  await page.getByRole("button", { name: "End" }).click();
  await expect(page.getByText("Active interventions (0)")).toBeVisible();
  await expect(page.getByText("History (1)")).toBeVisible();

  // The chart scope switches when a state is chosen.
  await page.getByRole("tab", { name: "Charts" }).click();
  await page.locator(".state-pick select").selectOption({ label: "California" });
  await expect(page.locator(".scope nav")).toContainText("California");
});
