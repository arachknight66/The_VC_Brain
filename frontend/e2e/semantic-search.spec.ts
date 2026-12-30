import { expect, test } from "@playwright/test";

const company = { company_id: "company-semantic", name: "Harbor Climate", sector: "Climate", stage: "Seed", updated_at: "2026-11-16T12:00:00Z" };
const organization = { id: "org-semantic", name: "Semantic Test Fund" };

async function openWorkspace(page: import("@playwright/test").Page, role = "member") {
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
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
  await expect(page.getByRole("heading", { name: "Companies", level: 1 })).toBeVisible();
}

test("semantic search requires per-request disclosure and reports lexical fallback honestly", async ({ page }) => {
  let calls = 0;
  await openWorkspace(page);
  await page.route("**/companies/semantic-search?*", async (route) => {
    calls += 1;
    const url = new URL(route.request().url());
    expect(url.searchParams.get("use_embeddings")).toBe("true");
    expect(url.searchParams.get("external_processing_acknowledged")).toBe("true");
    return route.fulfill({ json: { results: [], mode: "lexical", embedding_status: "budget_exhausted" } });
  });

  await page.getByRole("tab", { name: "By meaning" }).click();
  await page.getByLabel("Semantic search query").fill("climate risk analytics");
  await expect(page.getByRole("button", { name: "Search meaning" })).toBeDisabled();
  await page.getByLabel(/I understand this query may be sent/).check();
  await page.getByRole("button", { name: "Search meaning" }).click();
  await expect(page.getByRole("status")).toContainText("spend cap blocked");
  await expect(page.getByText(/Vector ranking is active/)).toHaveCount(0);
  expect(calls).toBe(1);
  await expect(page.getByRole("button", { name: "Search meaning" })).toBeDisabled();
});

test("viewers can use semantic search but cannot index summaries", async ({ page }) => {
  await openWorkspace(page, "viewer");
  await page.getByRole("tab", { name: "By meaning" }).click();
  await expect(page.getByRole("heading", { name: "Search by meaning" })).toBeVisible();
  await expect(page.getByText(/Add company summary to semantic index/)).toHaveCount(0);
  await expect(page.getByText(/Add this evaluation summary to semantic index/)).toHaveCount(0);
});
