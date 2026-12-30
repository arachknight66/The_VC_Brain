import { expect, test, type Page } from "@playwright/test";

const organization = { id: "org-delete", name: "Orbit Ventures" };
const purgeAfter = "2026-11-23T12:00:00Z";

async function mockWorkspace(page: Page, options?: { pending?: boolean; searchReturns423?: boolean }) {
  let status: "active" | "pending" = options?.pending ? "pending" : "active";
  let restoreAttempts = 0;
  const deletions: Array<{ confirmation: string; method: string; contentType: string | undefined }> = [];

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "admin" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/organization/restore")) {
      restoreAttempts += 1;
      if (restoreAttempts === 1) return route.fulfill({ status: 503, json: { detail: "Restore service is temporarily unavailable." } });
      status = "active";
      return route.fulfill({ json: { deletion_status: "active", deleted_at: null, purge_after: null } });
    }
    if (path.endsWith("/organization")) {
      if (request.method() === "DELETE") {
        const body = request.postDataJSON() as { confirmation: string };
        deletions.push({ confirmation: body.confirmation, method: request.method(), contentType: request.headers()["content-type"] });
        status = "pending";
      }
      const purgeJob = status === "pending" ? request.method() === "DELETE" ? {
        status: "queued", available_at: purgeAfter, attempt_count: 0, failure_code: null, failure_detail: null,
      } : {
        status: "queued", available_at: "2026-11-16T14:00:00Z", attempt_count: 2,
        failure_code: "storage_unavailable", failure_detail: "Private storage timed out; cleanup will retry automatically.",
      } : null;
      return route.fulfill({ json: {
        deletion_status: status,
        deleted_at: status === "pending" ? "2026-11-16T12:00:00Z" : null,
        purge_after: status === "pending" ? purgeAfter : null,
        purge_job: purgeJob,
      } });
    }
    if (path.endsWith("/companies/search")) {
      if (options?.searchReturns423 || status === "pending") {
        return route.fulfill({ status: 423, json: { error: "organization_deletion_pending", detail: "This organization is read-only while deletion is pending" } });
      }
      return route.fulfill({ json: { results: [], next_cursor: null } });
    }
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/invitations")) return route.fulfill({ json: { invitations: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: {
      generated_at: "2026-11-16T12:00:00Z",
      queue: { queued: 0, running: 0, awaiting_review: 0, failed_last_7d: 0, oldest_queued_seconds: 0 },
      provider_usage_30d: { settled_usd: 0 },
      provider_usage_outstanding: { reserved_usd: 0 },
      provider_reviews_pending: 0,
      storage: { used_bytes: 0, reserved_bytes: 0, limit_bytes: 0 },
    } });
    return route.fulfill({ json: {} });
  });
  return { deletions };
}

test("confirms exact organization name, enters recovery mode, and restores after a retryable failure", async ({ page }) => {
  const { deletions } = await mockWorkspace(page);
  await page.goto("/?organizationId=org-delete");
  await expect(page.getByRole("heading", { name: "Companies", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: /^Settings/ }).click();
  await page.getByRole("button", { name: "Export and delete" }).click();

  const lifecycle = page.locator(".product-organization-lifecycle");
  const confirmation = lifecycle.getByLabel(/Type Orbit Ventures to schedule deletion/);
  const deleteButton = lifecycle.getByRole("button", { name: "Schedule deletion" });
  await expect(deleteButton).toBeDisabled();
  await confirmation.fill("orbit ventures");
  await expect(deleteButton).toBeDisabled();
  await confirmation.fill(organization.name);
  await expect(deleteButton).toBeEnabled();
  await deleteButton.click();

  expect(deletions).toEqual([{ confirmation: organization.name, method: "DELETE", contentType: "application/json" }]);
  await expect(page.getByRole("heading", { name: "Orbit Ventures is scheduled for deletion" })).toBeVisible();
  await expect(page.getByText("Permanent deletion is scheduled for")).toBeVisible();
  const cleanup = page.locator(".organization-purge-status");
  await expect(cleanup).toContainText("Last cleanup attempt needs a retry");
  await expect(cleanup).toContainText("storage unavailable");
  await expect(cleanup).toContainText("attempt 2");
  await expect(cleanup).toContainText("Private storage timed out; cleanup will retry automatically.");
  await expect(cleanup).toContainText("Next worker attempt:");
  await expect(cleanup).toContainText("Automatic retry is scheduled when capacity is available.");
  await expect(page.getByRole("button", { name: "Add a company" })).toHaveCount(0);

  await page.getByRole("button", { name: "Restore organization" }).click();
  await expect(page.locator(".product-deletion-state p.invite-popover-error")).toContainText("Restore service is temporarily unavailable.");
  await expect(page.getByRole("heading", { name: "Orbit Ventures is scheduled for deletion" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace view" })).toHaveCount(0);

  await page.getByRole("button", { name: "Restore organization" }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace view" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Orbit Ventures is scheduled for deletion" })).toHaveCount(0);
});

test("keeps the selected organization and recovery screen when an API request returns deletion-pending 423", async ({ page }) => {
  await mockWorkspace(page, { pending: true, searchReturns423: true });
  await page.goto("/?organizationId=org-delete");
  await expect(page.getByRole("heading", { name: "Orbit Ventures is scheduled for deletion" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace view" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Restore organization" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add a company" })).toHaveCount(0);
  await expect(page).toHaveURL(/organizationId=org-delete/);
});
