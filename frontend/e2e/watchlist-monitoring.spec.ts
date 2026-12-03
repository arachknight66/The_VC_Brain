import { expect, test } from "@playwright/test";

const organization = { id: "org-watchlist", name: "Watchlist Monitoring Fund" };

test("explains watchlist source additions, disappearances, and changed snippets safely", async ({ page }) => {
  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "member" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [{
      watchlist_id: "watch-meridian",
      company_id: "company-meridian",
      company_name: "Meridian Bio",
      last_success_at: "2026-11-15T12:00:00Z",
      next_refresh_at: "2026-11-17T12:00:00Z",
      last_error: null,
      latest_status: "available",
      latest_observed_at: "2026-11-16T12:00:00Z",
      latest_results: [{ title: "Meridian Bio company update", url: "https://meridian.example/news", excerpt: "Current update", score: 0.92 }],
      latest_error_code: null,
      latest_change: {
        kind: "indexed_source_content_changed",
        interpretation: "The title or search excerpt changed for one or more stable source URLs. Review the linked original; a search-snippet change is not verified company momentum.",
        removed_sources: [{ title: "Meridian Bio launch announcement", url: "https://news.example.org/meridian-launch" }],
        updated_sources: [{
          url: "https://meridian.example/news",
          previous_title: "Meridian Bio company update",
          title: "Meridian Bio clinical data update",
          previous_excerpt: "The company plans to publish results in June.",
          excerpt: "The company plans to publish results in September.",
        }],
      },
      last_success_observed_at: "2026-11-15T12:00:00Z",
      last_success_results: [],
    }] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Discovery" }).click();
  const watchlist = page.locator(".watchlist-panel");
  await expect(watchlist.getByRole("heading", { name: /Watchlist/ })).toBeVisible();
  await expect(watchlist).toContainText("The title or search excerpt changed for one or more stable source URLs.");
  const removedSource = watchlist.getByRole("link", { name: "Meridian Bio launch announcement" });
  await expect(removedSource).toHaveAttribute("href", "https://news.example.org/meridian-launch");
  await expect(removedSource).toHaveAttribute("target", "_blank");
  await expect(removedSource).toHaveAttribute("rel", /noreferrer/);
  await expect(watchlist).toContainText("Indexed source text changed");
  const sourceReview = watchlist.getByRole("link", { name: "Review original source" });
  await expect(sourceReview).toHaveAttribute("href", "https://meridian.example/news");
  await watchlist.getByText("Compare previous and current snapshot").click();
  await expect(watchlist).toContainText("Previous excerpt: The company plans to publish results in June.");
  await expect(watchlist).toContainText("Current excerpt: The company plans to publish results in September.");
  await expect(watchlist).toContainText("not verified company momentum");
});
