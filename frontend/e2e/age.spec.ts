import { expect, test, type Page } from "@playwright/test";

// Set PLAGUE_E2E_SHOTS=<dir> to save screenshots of the age views for a visual check.
const shots = process.env.PLAGUE_E2E_SHOTS;

async function shot(page: Page, name: string): Promise<void> {
  if (!shots) return;
  for (const t of ["light", "dark"]) {
    const toggle = page.getByRole("button", { name: `Switch to ${t} mode` });
    if (await toggle.count()) await toggle.click();
    await page.locator(".charts").screenshot({ path: `${shots}/${name}-${t}.png` });
  }
}

test.beforeEach(async ({ request }) => {
  await request.delete("/api/sim");
});

test("break charts down by age group", async ({ page }) => {
  if (shots) await page.setViewportSize({ width: 1400, height: 3000 });
  await page.goto("/");
  await page.getByLabel("Preset (illustrative)").selectOption("covidLike");
  await page.getByLabel("Seed", { exact: true }).fill("4242");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator(".daynum")).toHaveText("Day 0");

  await page.getByLabel("Speed").selectOption("50");
  await page.getByRole("button", { name: /Play/ }).click();
  await expect.poll(async () => Number((await page.locator(".daynum").innerText()).replace(/\D+/g, "")), { timeout: 30_000 }).toBeGreaterThan(150);
  await page.getByRole("button", { name: /Pause/ }).click();

  // Default: totals, no age table.
  await expect(page.getByText("So far, by age")).toHaveCount(0);

  // Age breakdown: summary table plus per-age charts (stacked at national scope).
  await page.getByRole("radio", { name: "Age" }).check({ force: true });
  await expect(page.getByText("So far, by age")).toBeVisible();
  const table = page.locator(".summary table");
  await expect(table.locator("tbody tr")).toHaveCount(6); // 5 groups + all ages
  await expect(table.locator("tbody tr").last()).toContainText("All ages");
  await expect(page.getByText("Active infections by age (people, stacked)")).toBeVisible();
  await expect(page.locator("figcaption", { hasText: "R_eff (approximate)" })).toBeVisible(); // whole-population charts stay
  await shot(page, "age-stacked");

  // Per 100k: one line per group, as a rate within that group.
  await page.getByLabel("Per 100k").check();
  await expect(page.getByText("Active infections by age (per 100k in each group)")).toBeVisible();
  await page.getByRole("radio", { name: "Deaths" }).check({ force: true });
  await expect(page.getByText(/Daily new deaths by age/)).toBeVisible();
  await shot(page, "age-per100k");

  // A state keeps the breakdown; a county falls back to totals (no per-age county data).
  await page.locator(".state-pick select").selectOption({ label: "California" });
  await expect(page.locator(".scope strong")).toHaveText("California");
  await expect(page.getByText("So far, by age")).toBeVisible();
  await expect(table.locator("tbody tr").last()).toContainText("All ages");
  await shot(page, "age-state");
});
