import { expect, test } from "@playwright/test";

const organization = { id: "org-field-guide", name: "Field Guide Fund" };

async function openWorkspace(page: import("@playwright/test").Page) {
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

test("searches the field guide and recovers from an empty result", async ({ page }) => {
  await openWorkspace(page);
  const trigger = page.getByRole("button", { name: "Field guide" });
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: "Field guide" });
  await expect(dialog).toBeVisible();
  const search = page.getByRole("searchbox", { name: "Search the field guide" });
  await expect(search).toBeFocused();
  await search.fill("recovery");
  const recovery = page.getByRole("button", { name: /Recover from a source outage/ });
  await expect(recovery).toBeVisible();
  await recovery.click();
  await expect(dialog.getByRole("heading", { name: "Recover from a source outage" })).toBeVisible();
  await expect(dialog).toContainText("A partial result keeps successful stages");

  await search.fill("no such guide topic");
  await expect(dialog).toContainText("No guide topics match that search");
  await expect(dialog.getByRole("heading", { name: "No matches yet" })).toBeVisible();
  await dialog.getByRole("button", { name: "Show all topics" }).click();
  await expect(dialog.getByRole("button", { name: /Read a finding’s evidence/ })).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
});

test("opens the field guide with its keyboard shortcut and ignores shortcuts while typing", async ({ page }) => {
  await openWorkspace(page);
  const dialog = page.getByRole("dialog", { name: "Field guide" });
  const trigger = page.getByRole("button", { name: "Field guide" });

  // The button becoming visible can precede hydration, so exercise it once to
  // ensure the client shortcut listener is installed before sending the key.
  await trigger.click();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");

  await page.keyboard.press("Control+/");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");

  const search = page.getByRole("searchbox", { name: "Search the field guide" });
  await page.getByRole("button", { name: "Field guide" }).click();
  await search.fill("evidence");
  await search.press("Control+/");
  await expect(dialog).toBeVisible();
  await expect(search).toHaveValue("evidence");
});
