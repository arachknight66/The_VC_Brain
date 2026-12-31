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

  await expect(page.getByText("Aurora Seed Ventures")).toBeVisible();
});

test("anonymous landing page shows a labelled example claim, the demo limits, and a working path to sign in", async ({ browser }) => {
  const context = await browser.newContext({
    extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" },
  });
  const page = await context.newPage();
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Venture diligence where every claim keeps its source" })).toBeVisible();
  await expect(page.getByText(/Illustrative dossier · not live research/)).toBeVisible();

  const claims = page.getByRole("group", { name: "Claims found in the deck" }).getByRole("button");
  expect(await claims.count()).toBeGreaterThan(1);
  await claims.nth(1).click();
  await expect(claims.nth(1)).toHaveAttribute("aria-pressed", "true");
  await expect(claims.first()).toHaveAttribute("aria-pressed", "false");

  await expect(page.getByRole("heading", { name: "A free demo, with limits" })).toBeVisible();
  await expect(page.getByText("10 a month")).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText(/pricing|upgrade|request (pro|team)/i);

  await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Continue with Google/ })).toBeVisible();
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByLabel("Full name")).toBeVisible();
  await expect(page.getByLabel("Work email")).toBeVisible();
  await expect(page.getByLabel("Password")).toBeVisible();
  await context.close();
});

test("a wrong address shows the not-found page with a way back", async ({ browser }) => {
  const context = await browser.newContext({ extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" } });
  const page = await context.newPage();
  const response = await page.goto("/reports/does-not-exist");
  expect(response?.status()).toBe(404);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toBeVisible();
  await main.getByRole("link").first().click();
  await expect(page).not.toHaveURL(/does-not-exist/);
  await context.close();
});

test("email sign-up asks for confirmation instead of opening a workspace", async ({ browser }) => {
  const context = await browser.newContext({ extraHTTPHeaders: { "x-forwarded-host": "app.vcbrain.example" } });
  const page = await context.newPage();
  let delivery = "email";
  await page.route("**/api/auth/email/register", (route) =>
    route.fulfill({
      status: 202,
      json: {
        status: delivery === "email" ? "confirmation_required" : "unconfigured",
        delivery_mode: delivery,
        expires_in_minutes: 15,
      },
    }),
  );
  await page.goto("/login");
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await page.getByLabel("Full name").fill("Ada Partner");
  await page.getByLabel("Work email").fill("ada@fund.vc");
  await page.getByLabel("Password").fill("Correct-Horse-2026");
  await page.getByRole("button", { name: "Create email account" }).click();
  await expect(page.getByText(/open the confirmation link in this browser/)).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);

  delivery = "unconfigured";
  await page.getByRole("button", { name: "Create email account" }).click();
  await expect(page.getByText(/Email delivery is not configured yet/)).toBeVisible();
  await context.close();
});

test("multi-step onboarding supports thesis setup, teammate invites, and workspace launch", async ({ page }) => {
  await page.route("**/api/organizations**", async (route) => {
    if (route.request().method() === "POST") {
      const payload = route.request().postDataJSON() as { name?: string; fund_type?: string; thesis_summary?: string };
      expect(payload.name).toBe("Meridian Deep Tech");
      expect(payload.fund_type).toBe("fund");
      expect(payload.thesis_summary).toContain("Series A");
      expect(payload.thesis_summary).toContain("AI & Infra");
      return route.fulfill({
        status: 201,
        json: {
          organization: { id: "org_meridian", name: "Meridian Deep Tech", deletion_status: "active", purge_after: null },
          organizations: [{ id: "org_meridian", name: "Meridian Deep Tech", deletion_status: "active", purge_after: null }],
          role: "admin",
        },
      });
    }
    return route.fulfill({
      json: {
        organization: { id: "org_meridian", name: "Meridian Deep Tech", deletion_status: "active", purge_after: null },
        organizations: [{ id: "org_meridian", name: "Meridian Deep Tech", deletion_status: "active", purge_after: null }],
        role: "admin",
      },
    });
  });
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path.endsWith("/invitations") && req.method() === "POST") {
      return route.fulfill({ status: 201, json: { invite_url: "https://app.example.test/accept-invitation?token=tok123" } });
    }
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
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
    return route.fulfill({ json: {} });
  });

  await page.goto("/onboarding");
  await expect(page.getByText("Step 1 of 3")).toBeVisible();
  await page.getByLabel("Workspace or fund name").fill("Meridian Deep Tech");
  await page.getByRole("button", { name: /VC Fund/ }).click();
  await page.getByRole("button", { name: "Continue to thesis" }).click();

  await expect(page.getByText("Step 2 of 3")).toBeVisible();
  await page.getByRole("button", { name: "Series A" }).click();
  await page.getByRole("button", { name: "AI & Infra" }).click();
  await page.getByLabel("Investment thesis (optional)").fill("European deep-tech infrastructure");
  await page.getByRole("button", { name: "Create workspace" }).click();

  await expect(page.getByText("Step 3 of 3")).toBeVisible();
  await expect(page.getByText("Workspace active")).toBeVisible();
  await page.getByLabel("Teammate email").fill("partner@meridian.vc");
  await page.getByRole("button", { name: "Create link" }).click();
  await expect(page.getByText("partner@meridian.vc")).toBeVisible();

  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(page.getByText("Meridian Deep Tech")).toBeVisible();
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
  await expect(page.getByText("Starting the service")).toBeVisible();
  await expect(page.getByText("Wake Fund")).toBeVisible({ timeout: 6000 });
});

test("signs out from a real button press, and refuses the same post from another site", async ({ page, request }) => {
  await page.route("**/api/organizations**", (route) => route.fulfill({ status: 401, json: { error: "Authentication required" } }));
  await page.goto("/");
  const answered = page.waitForResponse((response) => response.url().endsWith("/api/auth/logout"));
  await page.getByRole("button", { name: "Sign in again" }).click();
  expect((await answered).status()).toBe(303);
  expect((await answered).headers().location).toBe("/login");

  for (const headers of [
    { "sec-fetch-site": "cross-site", origin: "null" },
    { "sec-fetch-site": "same-site", origin: "https://other.example" },
    { origin: "https://evil.example" },
    { origin: "null" },
  ] as Record<string, string>[]) {
    const refused = await request.post("/api/auth/logout", { headers, maxRedirects: 0 });
    expect(refused.status(), JSON.stringify(headers)).toBe(403);
  }
});
