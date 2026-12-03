import { expect, test, type Page } from "@playwright/test";

test.use({
  viewport: { width: 1440, height: 1000 },
  deviceScaleFactor: 1,
  reducedMotion: "reduce",
});

const organization = { id: "org-visual", name: "Northstar Ventures" };

async function prepareWorkspace(page: Page, theme: "light" | "dark", density: "comfortable" | "compact", failCompanySearch = false) {
  await page.addInitScript(({ theme, density }) => {
    localStorage.setItem("vc-brain-theme", theme);
    localStorage.setItem("vc-brain-density", density);
  }, { theme, density });

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "admin" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) {
      return failCompanySearch
        ? route.fulfill({ status: 503, json: { detail: "Company search is temporarily unavailable." } })
        : route.fulfill({ json: { results: [], next_cursor: null } });
    }
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({
      json: {
        generated_at: "2026-11-16T12:00:00Z",
        queue: { queued: 0, running: 0, awaiting_review: 0, failed_last_7d: 0, oldest_queued_seconds: 0 },
        provider_usage_30d: { settled_usd: 0 },
      provider_usage_outstanding: { reserved_usd: 0 },
      provider_reviews_pending: 0,
        storage: { used_bytes: 0, reserved_bytes: 0, limit_bytes: 0 },
      },
    });
    return route.fulfill({ json: {} });
  });
}

async function capture(page: Page, name: string) {
  await expect(page.locator(".product-shell")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await expect(page.locator(".product-shell")).toHaveAttribute("data-density", /comfortable|compact/);
  await expect(page.locator("html")).toHaveAttribute("data-theme", /light|dark/);
  await expect(page).toHaveScreenshot(`${name}.png`, {
    fullPage: true,
    animations: "disabled",
    caret: "hide",
    scale: "css",
  });
}

test("empty workspace visual baseline · light · comfortable", async ({ page }) => {
  await prepareWorkspace(page, "light", "comfortable");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Start with one company you’re curious about." })).toBeVisible();
  await capture(page, "empty-workspace-light-comfortable");
});

test("empty workspace visual baseline · light · compact", async ({ page }) => {
  await prepareWorkspace(page, "light", "compact");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Start with one company you’re curious about." })).toBeVisible();
  await capture(page, "empty-workspace-light-compact");
});

test("empty workspace visual baseline · dark · comfortable", async ({ page }) => {
  await prepareWorkspace(page, "dark", "comfortable");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Start with one company you’re curious about." })).toBeVisible();
  await capture(page, "empty-workspace-dark-comfortable");
});

test("empty workspace visual baseline · dark · compact", async ({ page }) => {
  await prepareWorkspace(page, "dark", "compact");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Start with one company you’re curious about." })).toBeVisible();
  await capture(page, "empty-workspace-dark-compact");
});

test("company search API failure is visible", async ({ page }) => {
  await prepareWorkspace(page, "light", "comfortable", true);
  await page.goto("/");
  await expect(page.locator(".product-error[role=alert]")).toContainText("Company search is temporarily unavailable.");
  await capture(page, "workspace-api-failure");
});

test("landing page visual baseline · light", async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
    extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" },
  });
  const page = await context.newPage();
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
  await expect(page.getByRole("heading", { name: "Venture diligence where every claim keeps its source" })).toBeVisible();
  await expect(page).toHaveScreenshot("landing-page-light.png", {
    fullPage: true,
    animations: "disabled",
    caret: "hide",
    scale: "css",
  });
  await context.close();
});

test("login page visual baseline · light", async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
    extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" },
  });
  const page = await context.newPage();
  await page.goto("/login");
  await page.evaluate(() => document.fonts.ready);
  await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
  await expect(page).toHaveScreenshot("login-page-light.png", {
    fullPage: true,
    animations: "disabled",
    caret: "hide",
    scale: "css",
  });
  await context.close();
});

test("onboarding wizard visual baseline · light", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("vc-brain-theme", "light");
  });
  await page.route("**/api/organizations**", (route) => route.fulfill({
    status: 403,
    json: { error: "no_membership", organizations: [] },
  }));
  await page.goto("/onboarding");
  await page.evaluate(() => document.fonts.ready);
  await expect(page.getByRole("heading", { name: "Create your venture workspace" })).toBeVisible();
  await expect(page).toHaveScreenshot("onboarding-wizard-light.png", {
    fullPage: true,
    animations: "disabled",
    caret: "hide",
    scale: "css",
  });
});
