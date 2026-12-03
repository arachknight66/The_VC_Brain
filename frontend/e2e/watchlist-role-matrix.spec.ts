import { expect, test } from "@playwright/test";

const organization = { id: "org-watch-role", name: "Watch Role Fund" };
const companies = [
  { company_id: "company-watch-one", name: "Meridian Bio", website_url: null, sector: "Biotech", stage: "Seed", pipeline_stage: "diligence", geography: "Pune", updated_at: "2026-11-16T12:00:00Z" },
  { company_id: "company-watch-two", name: "Orbit Labs", website_url: null, sector: "Climate", stage: "Pre-seed", pipeline_stage: "sourcing", geography: "Mumbai", updated_at: "2026-11-16T12:00:00Z" },
];

test("members manage the shared watchlist while viewers can only read it", async ({ page }) => {
  let role = "member";
  let watchlists: Array<Record<string, unknown>> = [];
  let writes = 0;
  let watchlistDeletes = 0;

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: companies, next_cursor: null } });
    if (path.endsWith("/watchlists") && request.method() === "GET") return route.fulfill({ json: { watchlists } });
    if (path.endsWith("/watchlists") && request.method() === "POST") {
      writes += 1;
      const { company_id } = request.postDataJSON() as { company_id: string };
      const company = companies.find((item) => item.company_id === company_id)!;
      const item = {
        watchlist_id: "watch-meridian", company_id, company_name: company.name,
        last_success_at: null, next_refresh_at: null, last_error: null, latest_status: null,
        latest_observed_at: null, latest_results: [], latest_error_code: null, latest_change: {},
        last_success_observed_at: null, last_success_results: [],
      };
      watchlists = [item];
      return route.fulfill({ status: 201, json: { watchlist: item, created: true } });
    }
    if (path.endsWith("/watchlists/watch-meridian") && request.method() === "DELETE") {
      watchlistDeletes += 1;
      watchlists = [];
      return route.fulfill({ json: { watchlist_id: "watch-meridian", status: "removed" } });
    }
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    if (path.endsWith("/companies/company-watch-one")) return route.fulfill({ json: { company: companies[0], evaluations: [], notes: [], decisions: [], tasks: [], ratings: [] } });
    if (path.endsWith("/companies/company-watch-two")) return route.fulfill({ json: { company: companies[1], evaluations: [], notes: [], decisions: [], tasks: [], ratings: [] } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await page.getByRole("textbox", { name: "Search company names" }).fill("Meridian");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("button", { name: /Meridian Bio/ }).click();
  await page.getByRole("button", { name: "Watch" }).click();
  await expect(page.getByText("Added to the team watchlist.")).toBeVisible();
  expect(writes).toBe(1);

  role = "viewer";
  await page.goto("/?organizationId=org-watch-role&company=company-watch-one");
  await expect(page.locator(".dossier-content")).toContainText("On watchlist");
  await expect(page.getByRole("button", { name: "Watch" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Remove Meridian Bio from watchlist" })).toHaveCount(0);
  expect(writes).toBe(1);
  expect(watchlistDeletes).toBe(0);

  role = "member";
  await page.goto("/?organizationId=org-watch-role");
  await page.getByRole("button", { name: "Discovery" }).click();
  const watchlist = page.locator(".watchlist-panel");
  await expect(watchlist).toContainText("Meridian Bio");
  await watchlist.getByRole("button", { name: "Remove Meridian Bio from watchlist" }).click();
  await expect(watchlist).toContainText("Removed from the team watchlist.");
  await expect(watchlist).not.toContainText("Meridian Bio");
  expect(watchlistDeletes).toBe(1);
});
