import { expect, test } from "@playwright/test";

const organization = { id: "org-memo", name: "Memo Recovery Fund" };
const company = {
  company_id: "company-memo", name: "Memo Recovery Co", website_url: null, sector: "Climate",
  stage: "Seed", pipeline_stage: "Diligence", geography: "Oslo", updated_at: "2026-11-16T12:00:00Z",
};
const revision = (version: number, markdown: string) => ({
  version, content: { markdown }, author_id: `user:member-${version}`,
  created_at: `2026-11-${15 + version}T12:00:00Z`,
});

test("preserves and rebases a memo draft after a concurrent revision", async ({ page }) => {
  let latestVersion = 1;
  let revisions = [revision(1, "## Thesis\n\nOriginal memo")];
  let saveAttempts = 0;
  const postedVersions: number[] = [];

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "member" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/companies/company-memo")) return route.fulfill({ json: {
      company: { ...company, profile: {}, version: 1 },
      evaluations: [{
        evaluation_id: "evaluation-memo", run_number: 1, status: "succeeded",
        result: { memo: { thesis: "Original memo" } }, created_at: "2026-11-15T12:00:00Z",
        completed_at: "2026-11-15T12:01:00Z", evidence: [], claims: [], artifacts: [],
      }],
      notes: [], decisions: [], tasks: [], ratings: [],
    } });
    if (path.endsWith("/evaluations/evaluation-memo/memo-revisions")) {
      if (route.request().method() === "GET") return route.fulfill({ json: { latest_version: latestVersion, revisions } });
      const body = route.request().postDataJSON() as { expected_version: number; content: { markdown: string } };
      postedVersions.push(body.expected_version);
      saveAttempts += 1;
      if (saveAttempts === 1) {
        latestVersion = 2;
        revisions = [revision(2, "## Thesis\n\nA teammate added a new customer proof point."), ...revisions];
        return route.fulfill({ status: 409, json: { detail: {
          code: "memo_revision_conflict", message: "A teammate saved a newer version.", current_version: 2,
        } } });
      }
      latestVersion = 3;
      revisions = [revision(3, body.content.markdown), ...revisions];
      return route.fulfill({ status: 201, json: { version: 3, content: body.content } });
    }
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/?organizationId=org-memo&company=company-memo");
  await page.getByRole("tab", { name: "Evaluations" }).click();
  const memo = page.getByRole("region", { name: "Versioned investment memo" });
  await expect(memo.getByLabel("Markdown draft")).toHaveValue("## Thesis\n\nOriginal memo");
  const draft = "## Thesis\n\nMy analysis adds the market-size caveat.";
  await memo.getByLabel("Markdown draft").fill(draft);
  await memo.getByRole("button", { name: "Save new revision" }).click();

  await expect(memo.getByRole("alert")).toContainText("A teammate saved a newer version.");
  await expect(memo.getByLabel("Markdown draft")).toHaveValue(draft);
  const comparison = memo.locator(".memo-conflict-comparison");
  await expect(comparison).toContainText("My analysis adds the market-size caveat.");
  await expect(comparison).toContainText("A teammate added a new customer proof point.");
  await memo.getByRole("button", { name: "Keep my draft on latest" }).click();
  await expect(memo.getByRole("status")).toContainText("Draft kept. Saving will create version 3.");
  await memo.getByRole("button", { name: "Save new revision" }).click();

  await expect(memo.getByRole("status")).toContainText("Saved as version 3.");
  await expect(memo.getByLabel("Markdown draft")).toHaveValue(draft);
  await expect(memo.getByText("Version 3", { exact: true })).toBeVisible();
  expect(postedVersions).toEqual([1, 2]);
});

test("two signed-in sessions preserve the losing editor draft after a concurrent memo save", async ({ browser }) => {
  let latestVersion = 1;
  let revisions = [revision(1, "## Thesis\n\nOriginal memo")];
  const companyDetail = {
    company: { ...company, profile: {}, version: 1 },
    evaluations: [{
      evaluation_id: "evaluation-memo", run_number: 1, status: "succeeded",
      result: { memo: { thesis: "Original memo" } }, created_at: "2026-11-15T12:00:00Z",
      completed_at: "2026-11-15T12:01:00Z", evidence: [], claims: [], artifacts: [],
    }],
    notes: [], decisions: [], tasks: [], ratings: [],
  };
  const contexts = [await browser.newContext(), await browser.newContext()];
  const pages = await Promise.all(contexts.map((context) => context.newPage()));

  for (const [index, page] of pages.entries()) {
    await page.route("**/api/organizations**", (route) => route.fulfill({
      json: { organization, organizations: [organization], role: "member", user_id: `member-${index + 1}` },
    }));
    await page.route("**/api/vc/api/v1/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
      if (path.endsWith(`/companies/${company.company_id}`)) return route.fulfill({ json: companyDetail });
      if (path.endsWith(`/evaluations/evaluation-memo/memo-revisions`)) {
        if (route.request().method() === "GET") return route.fulfill({ json: { latest_version: latestVersion, revisions } });
        const body = route.request().postDataJSON() as { expected_version: number; content: { markdown: string } };
        if (body.expected_version !== latestVersion) return route.fulfill({ status: 409, json: { detail: {
          code: "memo_revision_conflict", message: "A teammate saved a newer version.", current_version: latestVersion,
        } } });
        latestVersion += 1;
        const saved = revision(latestVersion, body.content.markdown);
        revisions = [saved, ...revisions];
        return route.fulfill({ status: 201, json: saved });
      }
      if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
      if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
      if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
      if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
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
    await page.goto(`/?organizationId=${organization.id}&company=${company.company_id}`);
    await page.getByRole("tab", { name: "Evaluations" }).click();
    await expect(page.getByRole("region", { name: "Versioned investment memo" }).getByLabel("Markdown draft"))
      .toHaveValue("## Thesis\n\nOriginal memo");
  }

  const [firstEditor, secondEditor] = pages.map((page) => page.getByRole("region", { name: "Versioned investment memo" }));
  const firstDraft = "## Thesis\n\nFirst partner added a diligence finding.";
  const secondDraft = "## Thesis\n\nSecond partner added a market-risk caveat.";
  await firstEditor.getByLabel("Markdown draft").fill(firstDraft);
  await secondEditor.getByLabel("Markdown draft").fill(secondDraft);
  await firstEditor.getByRole("button", { name: "Save new revision" }).click();
  await expect(firstEditor.getByRole("status")).toContainText("Saved as version 2.");

  await secondEditor.getByRole("button", { name: "Save new revision" }).click();
  await expect(secondEditor.getByRole("alert")).toContainText("A teammate saved a newer version.");
  await expect(secondEditor.getByLabel("Markdown draft")).toHaveValue(secondDraft);
  await expect(secondEditor.locator(".memo-conflict-comparison")).toContainText(firstDraft);
  await expect(secondEditor.locator(".memo-conflict-comparison")).toContainText(secondDraft);

  await secondEditor.getByRole("button", { name: "Keep my draft on latest" }).click();
  await expect(secondEditor.getByRole("status")).toContainText("Draft kept. Saving will create version 3.");
  await secondEditor.getByRole("button", { name: "Save new revision" }).click();
  await expect(secondEditor.getByRole("status")).toContainText("Saved as version 3.");
  expect(latestVersion).toBe(3);

  await Promise.all(contexts.map((context) => context.close()));
});
