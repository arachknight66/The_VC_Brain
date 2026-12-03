import { expect, test } from "@playwright/test";

test("self-serve onboarding creates a new organization workspace and lands in the live workspace", async ({ page }) => {
  let created = false;
  await page.route("**/api/organizations**", async (route) => {
    if (route.request().method() === "POST") {
      const payload = route.request().postDataJSON() as { name?: string; fund_type?: string };
      expect(payload.name).toBe("Aurora Seed Ventures");
      expect(payload.fund_type).toBe("solo");
      created = true;
      return route.fulfill({
        status: 201,
        json: {
          organization: { id: "org_aurora", name: "Aurora Seed Ventures", deletion_status: "active", purge_after: null },
          organizations: [{ id: "org_aurora", name: "Aurora Seed Ventures", deletion_status: "active", purge_after: null }],
          role: "admin",
        },
      });
    }
    if (!created) {
      return route.fulfill({ status: 403, json: { error: "no_membership", organizations: [] } });
    }
    return route.fulfill({
      json: {
        organization: { id: "org_aurora", name: "Aurora Seed Ventures", deletion_status: "active", purge_after: null },
        organizations: [{ id: "org_aurora", name: "Aurora Seed Ventures", deletion_status: "active", purge_after: null }],
        role: "admin",
      },
    });
  });
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/invitations")) return route.fulfill({ json: { invitations: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) {
      return route.fulfill({
        json: {
          generated_at: "2026-12-03T00:00:00Z",
          queue: { queued: 0, running: 0, awaiting_review: 0, failed_last_7d: 0, oldest_queued_seconds: 0 },
          provider_usage_30d: { settled_usd: 0 },
          provider_usage_outstanding: { reserved_usd: 0 },
          provider_reviews_pending: 0,
          storage: { used_bytes: 0, reserved_bytes: 0, limit_bytes: 0 },
        },
      });
    }
    if (path.endsWith("/organization")) return route.fulfill({ json: { deletion_status: "active", deleted_at: null, purge_after: null } });
    if (path.endsWith("/decision-scenarios")) return route.fulfill({ json: { scenarios: [] } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Create your venture workspace" })).toBeVisible();
  await page.getByLabel("Workspace or fund name").fill("Aurora Seed Ventures");
  await page.getByRole("button", { name: /Solo Investor/ }).click();
  await page.getByRole("button", { name: "Create workspace" }).click();

  await expect(page.getByText("Aurora Seed Ventures · private research")).toBeVisible();
});

test("anonymous sign-in landing page exposes Google and Email authentication options", async ({ browser }) => {
  const context = await browser.newContext({
    extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" },
  });
  const page = await context.newPage();
  await page.goto("/");
  await expect(page.getByRole("link", { name: /Continue with Google/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Magic link" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Full name")).toBeVisible();
  await expect(page.getByLabel("Work email")).toBeVisible();
  await expect(page.getByLabel("Password")).toBeVisible();
  await context.close();
});

test("cold-start wake-up banner appears on 503 service_waking_up and recovers automatically", async ({ page }) => {
  let attempts = 0;
  await page.route("**/api/organizations**", async (route) => {
    attempts += 1;
    if (attempts === 1) {
      return route.fulfill({
        status: 503,
        json: { error: "service_waking_up", detail: "The workspace engine is waking up from sleep (~30–60 s)." },
      });
    }
    return route.fulfill({
      json: {
        organization: { id: "org_wake", name: "Wake Fund", deletion_status: "active", purge_after: null },
        organizations: [{ id: "org_wake", name: "Wake Fund", deletion_status: "active", purge_after: null }],
        role: "member",
      },
    });
  });
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await expect(page.getByText("Waking up workspace engine (~30–60 s)…")).toBeVisible();
  await expect(page.getByText("Wake Fund · private research")).toBeVisible({ timeout: 6000 });
});
