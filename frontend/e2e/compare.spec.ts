import { expect, test, type Page } from "@playwright/test";

async function currentDay(page: Page): Promise<number> {
  const text = await page.locator(".daynum").innerText();
  return Number(text.replace(/\D+/g, ""));
}

async function playUntil(page: Page, day: number) {
  await page.getByRole("button", { name: /Play/ }).click();
  await expect.poll(() => currentDay(page), { timeout: 30_000 }).toBeGreaterThan(day);
  await page.getByRole("button", { name: /Pause/ }).click();
  await expect(page.locator(".badge")).toContainText("Paused");
}

// Each test starts from the setup screen: discard any run left by an earlier test.
test.beforeEach(async ({ request }) => {
  await request.delete("/api/sim");
});

test("branch a run, change one side, compare, and end the comparison", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Seed", { exact: true }).fill("4242");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator(".daynum")).toHaveText("Day 0");
  await page.getByLabel("Speed").selectOption("50");
  await playUntil(page, 20);
  const branchDay = await currentDay(page);

  // Branch: run B appears and the Interventions tab opens on run B.
  await page.getByRole("button", { name: /Branch/ }).click();
  await expect(page.locator(".runs .run-b")).toContainText(`Branch at day ${branchDay}`);
  await expect(page.getByRole("radio", { name: /^B · / })).toHaveAttribute("aria-checked", "true");
  await page.locator("#card-distancing").getByRole("button", { name: "Start" }).click();
  await expect(page.getByText(/takes effect in run B/)).toBeVisible();
  await expect(page.getByText("Active interventions in run B (1)")).toBeVisible();
  await page.getByRole("radio", { name: /^A · / }).click();
  await expect(page.getByText("Active interventions in run A (0)")).toBeVisible();

  // Both runs advance together.
  await playUntil(page, branchDay + 40);
  await page.getByRole("tab", { name: "Charts" }).click();
  const infections = page.locator(".scoreboard tr", { hasText: "Infections so far" });
  await expect(infections).toBeVisible();
  await expect(infections.locator("td").last()).toHaveClass(/better/); // distancing helped B

  // Age filter: the scoreboard and charts narrow to one age group.
  const allAges = await infections.locator("td").first().innerText();
  await page.getByRole("combobox", { name: /^Ages/ }).selectOption({ label: "80+" });
  await expect(page.getByText("Ages 80+ only")).toBeVisible();
  await expect(page.locator("figcaption", { hasText: "Active infections (people) · ages 80+" })).toBeVisible();
  await expect(infections.locator("td").first()).not.toHaveText(allAges);
  await page.getByRole("combobox", { name: /^Ages/ }).selectOption({ label: "All" });
  await expect(page.getByText("Ages 80+ only")).toHaveCount(0);

  // Timeline: scrubbing fetches the day for both runs (B's history includes the days before it
  // branched).
  const dayA = page.waitForResponse((r) => r.url().includes("/api/sim/map?day=10&run=a") && r.ok());
  const dayB = page.waitForResponse((r) => r.url().includes("/api/sim/map?day=10&run=b") && r.ok());
  await page.getByLabel("Day shown on the map").fill("10");
  await Promise.all([dayA, dayB]);
  await expect(page.getByRole("group", { name: "Map timeline" })).toContainText("Replay · day 10");
  await page.getByRole("group", { name: "Map timeline" }).getByRole("button", { name: "Live" }).click();

  // Map: at this window width the map area shows one map with an A / B / Δ switch.
  await page.getByRole("radio", { name: "Δ" }).click();
  await expect(page.locator(".legend")).toContainText("B better");
  await page.getByRole("button", { name: "Side by side" }).click();
  await expect(page.locator(".map canvas")).toHaveCount(2);

  // End the comparison keeping B: a single run again, with B's intervention.
  await page.locator(".end summary").click();
  await page.getByRole("button", { name: /Keep B only/ }).click();
  await expect(page.locator(".runs")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Branch/ })).toBeVisible();
  await page.getByRole("tab", { name: /Interventions/ }).click();
  await expect(page.getByText("Active interventions (1)")).toBeVisible();
});

test("compare two scenarios from the setup screen", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/Compare two scenarios/).check();
  await expect(page.getByRole("tab", { name: /^B · / })).toHaveAttribute("aria-selected", "true");
  await page.locator("#pathogen\\.r0").fill("3.5");
  await expect(page.locator(".diff")).toContainText("→ 3.5");
  await page.getByRole("button", { name: "Start comparison" }).click();
  await expect(page.locator(".runs .run-b")).toBeVisible();
  await expect(page.locator(".daynum")).toHaveText("Day 0");
  await page.getByLabel("Speed").selectOption("50");
  await playUntil(page, 30);
  await expect(page.locator(".scoreboard")).toBeVisible();
});
