import { expect, test, type Page } from "@playwright/test";

const organization = { id: "org-admin-controls", name: "Admin Controls Fund" };
const member = { user_id: "user-collaborator", email: "analyst@example.test", display_name: "Ari Analyst", role: "member" };

async function mockAdminWorkspace(page: Page) {
  let role = "admin";
  const writes: Array<{ path: string; method: string; userRole: string }> = [];
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (["POST", "PUT", "PATCH", "DELETE"].includes(request.method())) writes.push({ path, method: request.method(), userRole: role });
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) {
      if (request.method() === "GET") return route.fulfill({ json: { members: [member] } });
      return route.fulfill({ json: { member: { ...member, role: request.postDataJSON()?.role ?? member.role } } });
    }
    if (path.endsWith("/invitations")) {
      if (request.method() === "GET") return route.fulfill({ json: { invitations: [] } });
      return route.fulfill({ json: { invite_url: "https://app.example.test/invite/one-time" } });
    }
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
    if (path.endsWith("/organization") && request.method() === "PATCH") return route.fulfill({ json: request.postDataJSON() });
    if (path.endsWith("/organization")) return route.fulfill({ json: { thesis_summary: "Stages: Seed · No gambling", deletion_status: "active", deleted_at: null, purge_after: null } });
    return route.fulfill({ json: {} });
  });
  return { writes, setRole: (next: string) => { role = next; } };
}

test("admins can reach and use fund controls; members and viewers cannot access them", async ({ page }) => {
  const { writes, setRole } = await mockAdminWorkspace(page);
  await page.goto("/?organizationId=org-admin-controls");

  const openSection = async (section: string) => {
    await page.getByRole("button", { name: /^Settings/ }).click();
    await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: section }).click();
  };
  const invite = page.locator(".product-invite");
  const budget = page.locator(".product-budget");
  const team = page.locator(".product-team-access");
  const exportControl = page.locator(".product-organization-export");
  const lifecycle = page.locator(".product-organization-lifecycle");
  await openSection("Export and delete");
  await expect(exportControl).toBeVisible();
  await expect(lifecycle).toBeVisible();

  await openSection("Budget and storage");
  await budget.getByLabel("Daily limit (USD)").fill("25");
  await budget.getByRole("button", { name: "Save limits" }).click();
  await expect(budget).toContainText("Limits saved.");

  await openSection("Investment thesis");
  const thesis = page.getByRole("region", { name: "Investment thesis" });
  await expect(thesis.getByRole("button", { name: "Seed", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(thesis.getByLabel("Notes for your team")).toHaveValue("No gambling");
  await thesis.getByRole("button", { name: "Series A" }).click();
  await thesis.getByRole("button", { name: "FinTech" }).click();
  const savedThesis = page.waitForRequest((request) => request.method() === "PATCH" && request.url().includes("/organization?"));
  await thesis.getByRole("button", { name: "Save thesis" }).click();
  expect((await savedThesis).postDataJSON()).toEqual({ thesis_summary: "Stages: Seed, Series A · Sectors: FinTech · No gambling" });
  await expect(thesis.getByRole("status")).toContainText("Thesis saved.");

  await openSection("Team");
  await expect(invite).toBeVisible();
  await expect(team.getByText("Ari Analyst")).toBeVisible();
  await team.getByLabel("Role for analyst@example.test").selectOption("viewer");
  await expect(team).toContainText("Ari Analyst is now a viewer.");

  await invite.getByLabel("Email").fill("new.member@example.test");
  await invite.getByRole("button", { name: "Create link" }).click();
  await expect(invite.getByLabel("One-time invite link")).toHaveValue("https://app.example.test/invite/one-time");
  expect(writes.filter((write) => write.userRole === "admin").map(({ path, method }) => `${method} ${path}`)).toEqual([
    "PUT /api/vc/api/v1/budgets",
    "PATCH /api/vc/api/v1/organization",
    "PATCH /api/vc/api/v1/members/user-collaborator",
    "POST /api/vc/api/v1/invitations",
  ]);

  for (const nextRole of ["member", "viewer"]) {
    setRole(nextRole);
    const protectedWrites = writes.length;
    // A typed link to an administrator section falls back to the read-only team list.
    for (const section of ["team", "thesis", "budget", "data"]) {
      await page.goto(`/?organizationId=org-admin-controls&view=settings&section=${section}`);
      await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "Budget and storage" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Export and delete" })).toHaveCount(0);
      await expect(page.getByRole("combobox", { name: /^Role for/ })).toHaveCount(0);
      await expect(page.locator(".product-invite")).toHaveCount(0);
      await expect(page.locator(".product-budget")).toHaveCount(0);
      await expect(page.locator(".product-organization-export")).toHaveCount(0);
      await expect(page.locator(".product-organization-lifecycle")).toHaveCount(0);
    }
    expect(writes.slice(protectedWrites)).toEqual([]);
  }
});
