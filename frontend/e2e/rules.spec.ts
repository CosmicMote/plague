import { expect, test } from "@playwright/test";

// Set PLAGUE_E2E_SHOTS=<dir> to save screenshots of the rules UI for a visual check.
const shots = process.env.PLAGUE_E2E_SHOTS;

test.beforeEach(async ({ request }) => {
  await request.delete("/api/sim");
});

test("add an each-state hospital rule, watch it act, then remove it", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Preset (illustrative)").selectOption("covidLike");
  await page.getByLabel("Seed", { exact: true }).fill("4242");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator(".daynum")).toHaveText("Day 0");

  await page.getByRole("tab", { name: /Interventions/ }).click();
  await page.getByRole("button", { name: "+ New rule" }).click();
  // Defaults: each state, hospitalized above 20 per 100k, ends below 5, repeats.
  await expect(page.getByLabel("Rule area")).toHaveValue("each_state");
  await page.getByLabel("Start threshold").fill("10");
  await expect(page.locator(".preview")).toHaveText(
    "Social distancing / lockdown in each state separately. Starts when hospitalized rises above 10 per 100k; ends when it falls below 5 per 100k; repeats.",
  );
  if (shots) await page.locator(".tabbody").screenshot({ path: `${shots}/rules-form.png` });
  await page.getByRole("button", { name: "Add rule" }).click();

  const rules = page.locator(".list.rules li");
  await expect(rules).toHaveCount(1);
  await expect(rules.first()).toContainText("Not active in any state");
  // A bad threshold pair is rejected with a field message.
  await page.getByRole("button", { name: "+ New rule" }).click();
  await page.getByLabel("End threshold").fill("50");
  await page.getByRole("button", { name: "Add rule" }).click();
  await expect(page.locator(".rule-form .err")).toHaveText("must be below the start threshold");
  await page.getByRole("button", { name: "Cancel" }).click();

  await page.getByLabel("Speed").selectOption("50");
  await page.getByRole("button", { name: /Play/ }).click();
  await expect(rules.first().locator(".status")).toContainText(/Active in \d+ state/, { timeout: 40_000 });
  await page.getByRole("button", { name: /Pause/ }).click();
  await expect(page.locator(".badge")).toContainText("Paused");
  await expect(page.getByText(/Rule “Social distancing \/ lockdown” started in/).first()).toBeVisible();
  const group = page.locator("li.by-rule");
  await expect(group).toContainText("Social distancing / lockdown");
  if (shots) await page.locator(".tabbody").screenshot({ path: `${shots}/rules-active.png` });

  await rules.first().getByRole("button", { name: "Remove" }).click();
  await expect(rules).toHaveCount(0);
  await expect(group).toHaveCount(0); // its interventions were ended too
});
