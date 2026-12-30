import { expect, test } from "@playwright/test";

const organization = { id: "org-sub-test", name: "Horizon Seed" };

const subscriptionPayload = {
  billing_status: "payments_coming_soon",
  billing_notice: "Payments are not enabled yet. You are on a preview plan with no card on file.",
  subscription: {
    plan_code: "free",
    status: "active",
    seat_limit: 1,
    monthly_ai_cap_usd: 2,
    daily_ai_cap_usd: 1,
    storage_cap_bytes: 26214400,
    monthly_evaluations_limit: 10,
    feature_flags: { lexical_search: true, investor_chat: false, slack_alerts: false },
  },
  usage: {
    active_seats: 1,
    pending_invitations: 0,
    evaluations_this_month: 3,
    storage_used_bytes: 5242880,
    ai_spend_month_usd: 0.45,
  },
  plans: [
    { code: "free", display_name: "Free", tagline: "Solo angels", monthly_price_usd: 0, seat_limit: 1, monthly_ai_cap_usd: 2, daily_ai_cap_usd: 1, storage_cap_bytes: 26214400, monthly_evaluations_limit: 10, feature_flags: {} },
    { code: "pro", display_name: "Pro", tagline: "Active solo investors", monthly_price_usd: 29, seat_limit: 1, monthly_ai_cap_usd: 25, daily_ai_cap_usd: 5, storage_cap_bytes: 262144000, monthly_evaluations_limit: 100, feature_flags: { investor_chat: true } },
    { code: "team", display_name: "Team", tagline: "Boutique VC funds", monthly_price_usd: 99, seat_limit: 10, monthly_ai_cap_usd: 150, daily_ai_cap_usd: 25, storage_cap_bytes: 1073741824, monthly_evaluations_limit: 500, feature_flags: { investor_chat: true, slack_alerts: true } },
    { code: "enterprise", display_name: "Enterprise", tagline: "Institutional funds", monthly_price_usd: null, seat_limit: null, monthly_ai_cap_usd: 1000, daily_ai_cap_usd: 150, storage_cap_bytes: 10737418240, monthly_evaluations_limit: null, feature_flags: { investor_chat: true, slack_alerts: true, sso_saml: true } },
  ],
  upgrade_requests: [],
};

test("admins can view plan usage and submit a payment-free upgrade request; viewers see read-only plans", async ({ page }) => {
  let role = "admin";
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path.endsWith("/subscription") && req.method() === "GET") return route.fulfill({ json: subscriptionPayload });
    if (path.endsWith("/subscription/upgrade-request") && req.method() === "POST") {
      const body = req.postDataJSON() as { requested_plan_code: string; team_size_estimate?: number; note?: string };
      return route.fulfill({
        status: 201,
        json: {
          request: {
            request_id: "subreq_demo1",
            current_plan_code: "free",
            requested_plan_code: body.requested_plan_code,
            team_size_estimate: body.team_size_estimate ?? null,
            note: body.note ?? "",
            status: "pending",
            created_at: "2026-12-03T12:00:00Z",
          },
          billing_status: "payments_coming_soon",
          message: "Upgrade request recorded. No payment has been collected.",
        },
      });
    }
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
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
    return route.fulfill({ json: {} });
  });

  await page.goto("/?view=settings");
  await page.getByRole("button", { name: "Plan and usage" }).click();
  await expect(page.getByRole("heading", { name: "Workspace plan and usage" })).toBeVisible();
  await expect(page.getByText("Payments are not enabled yet.")).toBeVisible();
  await expect(page.getByText("3 of 10")).toBeVisible();
  await expect(page.getByText(/Invoices will appear here once billing opens/)).toBeVisible();

  await page.getByRole("button", { name: "Request Team" }).click();
  await page.getByLabel("Team size (optional)").fill("6");
  await page.getByLabel("Notes or timeline (optional)").fill("Q1 seed fund");
  await page.getByRole("button", { name: "Submit upgrade request" }).click();
  await expect(page.getByText("Upgrade request recorded. No payment has been collected.")).toBeVisible();
  await expect(page.getByText("Free to Team")).toBeVisible();

  // Switch to viewer role and confirm upgrade controls are disabled
  role = "viewer";
  await page.goto("/?view=settings");
  await page.getByRole("button", { name: "Plan and usage" }).click();
  await expect(page.getByText("Current plan", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Request / })).toHaveCount(0);
});
