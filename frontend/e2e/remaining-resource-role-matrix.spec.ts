import { expect, test } from "@playwright/test";

const organization = { id: "org-resource-roles", name: "Resource Roles Fund" };
const companyId = "company-resource-roles";
const company = {
  company_id: companyId, name: "Meridian Bio", website_url: null, sector: "Biotech", stage: "Seed",
  pipeline_stage: "diligence", geography: "Pune", updated_at: "2026-11-16T12:00:00Z",
};
const evaluationId = "evaluation-resource-roles";

test("admins and members can edit pipeline stages, memos, and saved searches while viewers can only read and apply", async ({ page }) => {
  let role: "admin" | "member" | "viewer" = "member";
  let pipelineStage: string | null = company.pipeline_stage;
  let companyVersion = 1;
  let revisions = [{
    version: 1, content: { markdown: "## Thesis\n\nInitial partner assessment." },
    author_id: "user:admin-1", created_at: "2026-11-16T12:00:00Z",
  }];
  let savedSearches: Array<Record<string, unknown>> = [];
  const writes: Array<{ path: string; method: string; role: string }> = [];
  const searchQueries: URLSearchParams[] = [];

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) writes.push({ path, method, role });

    if (path.endsWith("/companies/search")) {
      searchQueries.push(new URL(request.url()).searchParams);
      return route.fulfill({ json: { results: [{ ...company, pipeline_stage: pipelineStage }], next_cursor: null } });
    }
    if (path.endsWith(`/companies/${companyId}/pipeline-stage`) && method === "PATCH") {
      const body = request.postDataJSON() as { pipeline_stage: string | null; expected_version: number };
      expect(body.expected_version).toBe(companyVersion);
      pipelineStage = body.pipeline_stage;
      companyVersion += 1;
      return route.fulfill({ json: { company: { pipeline_stage: pipelineStage, version: companyVersion } } });
    }
    if (path.endsWith(`/evaluations/${evaluationId}/memo-revisions`)) {
      if (method === "GET") return route.fulfill({ json: { latest_version: revisions[0]?.version ?? 0, revisions } });
      const body = request.postDataJSON() as { expected_version: number; content: { markdown: string } };
      expect(body.expected_version).toBe(revisions[0]?.version ?? 0);
      const revision = {
        version: body.expected_version + 1, content: body.content,
        author_id: `user:${role}-1`, created_at: "2026-11-17T12:00:00Z",
      };
      revisions = [revision, ...revisions];
      return route.fulfill({ status: 201, json: revision });
    }
    if (path.endsWith("/saved-searches")) {
      if (method === "GET") return route.fulfill({ json: { saved_searches: savedSearches } });
      if (method === "POST") {
        const body = request.postDataJSON() as { name: string; query: string; filters: Record<string, string> };
        const saved = { saved_search_id: `saved-${role}`, ...body, created_at: "2026-11-17T12:00:00Z" };
        savedSearches = [saved];
        return route.fulfill({ status: 201, json: { saved_search: saved } });
      }
      const id = path.split("/").at(-1);
      savedSearches = savedSearches.filter((item) => item.saved_search_id !== id);
      return route.fulfill({ status: 204, body: "" });
    }
    if (path.endsWith(`/companies/${companyId}`)) return route.fulfill({ json: {
      company: { ...company, pipeline_stage: pipelineStage, version: companyVersion, profile: {} },
      evaluations: [{
        evaluation_id: evaluationId, run_number: 1, status: "succeeded",
        result: { memo: { thesis: "Initial partner assessment." } }, created_at: "2026-11-16T12:00:00Z",
        completed_at: "2026-11-16T12:01:00Z", evidence: [], claims: [], artifacts: [],
      }], notes: [], decisions: [], tasks: [], ratings: [],
    } });

    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: {
      generated_at: "2026-11-17T12:00:00Z",
      queue: { queued: 0, running: 0, awaiting_review: 0, failed_last_7d: 0, oldest_queued_seconds: 0 },
      provider_usage_30d: { settled_usd: 0 },
      provider_usage_outstanding: { reserved_usd: 0 },
      provider_reviews_pending: 0,
      storage: { used_bytes: 0, reserved_bytes: 0, limit_bytes: 0 },
    } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/?organizationId=org-resource-roles");
  await page.getByLabel("Search company names").fill("Meridian");
  await page.getByLabel("Filter by sector").fill("Biotech");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  const savedSearchPanel = page.getByRole("region", { name: "Saved searches" });
  await savedSearchPanel.getByLabel("Name this filter").fill("Biotech watch");
  await savedSearchPanel.getByRole("button", { name: "Save filter" }).click();
  await expect(savedSearchPanel).toContainText("Search saved for this team.");

  await page.getByRole("button", { name: /Meridian Bio/ }).click();
  const stage = page.getByRole("region", { name: "Investment pipeline stage" });
  await stage.getByLabel("Move this company through your review pipeline").selectOption("ic_ready");
  await stage.getByRole("button", { name: "Save stage" }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  const memo = page.getByRole("region", { name: "Versioned investment memo" });
  await memo.getByLabel("Markdown draft").fill("## Thesis\n\nMember diligence is ready for IC.");
  await memo.getByRole("button", { name: "Save new revision" }).click();
  await expect(memo.getByRole("status")).toContainText("Saved as version 2.");

  role = "admin";
  await page.goto(`/?organizationId=${organization.id}&company=${companyId}`);
  await stage.getByLabel("Move this company through your review pipeline").selectOption("portfolio");
  await stage.getByRole("button", { name: "Save stage" }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await memo.getByLabel("Markdown draft").fill("## Thesis\n\nAdmin review confirms portfolio stage.");
  await memo.getByRole("button", { name: "Save new revision" }).click();
  await expect(memo.getByRole("status")).toContainText("Saved as version 3.");

  role = "viewer";
  const writesBeforeViewer = writes.length;
  await page.goto(`/?organizationId=${organization.id}&company=${companyId}`);
  await expect(page.getByRole("heading", { name: "Meridian Bio" })).toBeVisible();
  await expect(stage).toContainText("Portfolio · viewer access is read-only.");
  await expect(stage.getByLabel("Move this company through your review pipeline")).toHaveCount(0);
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await expect(memo.getByText("Viewer access · read only")).toBeVisible();
  await expect(memo.getByLabel("Markdown draft")).toHaveCount(0);
  await expect(memo).toContainText("Admin review confirms portfolio stage.");

  const viewerSearches = page.getByRole("region", { name: "Saved searches" });
  await expect(viewerSearches.getByRole("button", { name: /Biotech watch/ })).toBeVisible();
  await expect(viewerSearches.getByRole("button", { name: "Save filter" })).toHaveCount(0);
  await expect(viewerSearches.getByRole("button", { name: "Remove saved search Biotech watch" })).toHaveCount(0);
  await viewerSearches.getByRole("button", { name: /Biotech watch/ }).click();
  await expect(page.getByLabel("Search company names")).toHaveValue("Meridian");
  await expect(page.getByLabel("Filter by sector")).toHaveValue("Biotech");
  expect(searchQueries.at(-1)?.get("sector")).toBe("Biotech");
  expect(writes.slice(writesBeforeViewer)).toEqual([]);

  expect(writes.filter((write) => write.method === "PATCH").map((write) => write.role)).toEqual(["member", "admin"]);
  expect(writes.filter((write) => write.path.endsWith("memo-revisions") && write.method === "POST").map((write) => write.role)).toEqual(["member", "admin"]);
  expect(writes.filter((write) => write.path.endsWith("/saved-searches") && write.method === "POST").map((write) => write.role)).toEqual(["member"]);
});
