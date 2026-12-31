import { expect, test } from "@playwright/test";

const organization = { id: "org-usage-test", name: "Horizon Seed" };
const usage = {
  limits: { seats: 5, evaluations_per_month: 10, ai_usd_per_month: 2, ai_usd_per_day: 1, storage_bytes: 26214400 },
  usage: { active_seats: 1, pending_invitations: 0, evaluations_this_month: 3, storage_used_bytes: 5242880, ai_spend_month_usd: 0.45 },
  resets_at: "2027-01-01T00:00:00+00:00",
};

for (const role of ["admin", "viewer"]) {
  test(`${role}s see the shared monthly limits, recover from a failure, and are offered nothing to buy`, async ({ page }) => {
    let failing = true;
    await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
    await page.route("**/api/vc/api/v1/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/usage")) return failing ? route.fulfill({ status: 503, json: { detail: "Usage is resting." } }) : route.fulfill({ json: usage });
      return route.fulfill({ json: { results: [], jobs: [], signals: [], watchlists: [], saved_searches: [], notifications: [], members: [], invitations: [] } });
    });

    await page.goto("/?view=settings");
    await page.getByRole("button", { name: "Usage and limits" }).click();
    await expect(page.getByText("Usage is resting.")).toBeVisible();
    failing = false;
    await page.getByRole("button", { name: "Retry" }).click();

    const section = page.getByRole("region", { name: "Usage and limits" });
    for (const text of ["3 of 10", "$0.45 of $2.00", "1 of 5", "5 MB of 25 MB"]) await expect(section.getByText(text, { exact: true })).toBeVisible();
    await expect(section).toContainText("start again on 1 January (UTC)");
    await expect(page.getByRole("button", { name: /request|upgrade|checkout/i })).toHaveCount(0);
  });
}
