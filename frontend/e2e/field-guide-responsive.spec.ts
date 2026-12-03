import { expect, test, type Page } from "@playwright/test";

const organization = { id: "org-field-guide-responsive", name: "Field Guide Fund" };

async function openWorkspace(page: Page) {
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role: "member" } }));
  await page.route("**/api/vc/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: new Date().toISOString(), queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Field guide" })).toBeVisible();
}

test("keeps guide topics and the selected article usable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await openWorkspace(page);
  await page.getByRole("button", { name: "Field guide" }).click();

  const dialog = page.getByRole("dialog", { name: "Field guide" });
  await expect(dialog).toBeVisible();
  await expect(page.getByRole("button", { name: /Start a company record/ })).toBeVisible();
  await page.getByRole("button", { name: /Understand external processing/ }).click();
  await expect(dialog.getByRole("heading", { name: "Understand external processing" })).toBeVisible();
  await expect(dialog).toContainText("Provider processing may occur outside the workspace storage region");

  const dimensions = await dialog.evaluate((element) => ({
    dialogScrollWidth: element.scrollWidth,
    dialogClientWidth: element.clientWidth,
    documentScrollWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  expect(dimensions.dialogScrollWidth).toBeLessThanOrEqual(dimensions.dialogClientWidth);
  expect(dimensions.documentScrollWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
});

test("disables guide animation when reduced motion is requested", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openWorkspace(page);
  await page.getByRole("button", { name: "Field guide" }).click();
  const dialog = page.getByRole("dialog", { name: "Field guide" });
  await expect(dialog).toBeVisible();
  await expect.poll(() => dialog.evaluate((element) => getComputedStyle(element).animationName)).toBe("none");
});
