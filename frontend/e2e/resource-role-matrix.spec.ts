import { expect, test } from "@playwright/test";

const organization = { id: "org-role-matrix", name: "Role Matrix Fund" };
const company = {
  company_id: "company-role-matrix",
  name: "Meridian Bio",
  website_url: null,
  sector: "Biotech",
  stage: "Seed",
  pipeline_stage: "diligence",
  geography: "Pune",
  updated_at: "2026-11-16T12:00:00Z",
};

test("members can update a shared diligence task and viewers can only read its status", async ({ page }) => {
  let role = "member";
  let taskStatus = "open";
  let taskUpdates = 0;
  const duplicateKeyWarnings: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && message.text().includes("same key")) duplicateKeyWarnings.push(message.text());
  });

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    if (path.endsWith("/companies/company-role-matrix/tasks/task-design-partners") && request.method() === "PATCH") {
      taskUpdates += 1;
      taskStatus = request.postDataJSON().status;
      return route.fulfill({ json: { task: {
        company_id: company.company_id, task_id: "task-design-partners", title: "Validate design partners", description: "Confirm three active pilots.",
        status: taskStatus, assigned_to: null, assignee_name: null, due_at: null, version: taskUpdates + 1,
      } } });
    }
    if (path.endsWith("/companies/company-role-matrix")) return route.fulfill({ json: {
      company,
      evaluations: [],
      notes: [],
      decisions: [],
      tasks: [{
        company_id: company.company_id, task_id: "task-design-partners", title: "Validate design partners", description: "Confirm three active pilots.",
        status: taskStatus, assigned_to: null, assignee_name: null, due_at: null, version: taskUpdates + 1,
      }],
      ratings: [],
    } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await page.getByRole("textbox", { name: "Search company names" }).fill("Meridian");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Meridian Bio/ }).click();

  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const tasks = page.getByRole("region", { name: "Diligence tasks" });
  await expect(tasks).toContainText("Validate design partners");
  const status = tasks.getByLabel("Update Validate design partners status");
  await status.selectOption("in_progress");
  await expect(status).toHaveValue("in_progress");
  expect(taskUpdates).toBe(1);

  role = "viewer";
  await page.goto("/?organizationId=org-role-matrix&company=company-role-matrix");
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const viewerTasks = page.getByRole("region", { name: "Diligence tasks" });
  await expect(viewerTasks).toContainText("Validate design partners");
  const viewerStatus = viewerTasks.getByLabel("Update Validate design partners status");
  await expect(viewerStatus).toHaveValue("in_progress");
  await expect(viewerStatus).toBeDisabled();
  await expect(viewerTasks.getByRole("button", { name: "Add diligence task" })).toHaveCount(0);
  expect(taskUpdates).toBe(1);
  expect(duplicateKeyWarnings).toEqual([]);
});

test("two signed-in sessions compare conflicting diligence task edits before choosing", async ({ browser }) => {
  let task = {
    company_id: company.company_id, task_id: "task-design-partners", title: "Validate design partners",
    description: "Confirm three active pilots.", status: "open", assigned_to: null, assignee_name: null,
    due_at: null, version: 1, created_by: "member-1", updated_by: "member-1",
    created_at: "2026-11-16T12:00:00Z", updated_at: "2026-11-16T12:00:00Z", completed_at: null,
  };
  const contexts = [await browser.newContext(), await browser.newContext()];
  const pages = await Promise.all(contexts.map((context) => context.newPage()));

  for (const [index, page] of pages.entries()) {
    await page.route("**/api/organizations**", (route) => route.fulfill({
      json: { organization, organizations: [organization], role: "member", user_id: `member-${index + 1}` },
    }));
    await page.route("**/api/vc/api/v1/**", async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
      if (path.endsWith("/companies/company-role-matrix/tasks/task-design-partners") && request.method() === "PATCH") {
        const body = request.postDataJSON() as { expected_version: number; title: string; description: string };
        if (body.expected_version !== task.version) return route.fulfill({ status: 409, json: { detail: {
          message: "Task changed in another session", current_version: task.version, current_task: task,
        } } });
        task = { ...task, title: body.title, description: body.description, version: task.version + 1 };
        return route.fulfill({ json: { task } });
      }
      if (path.endsWith("/companies/company-role-matrix")) return route.fulfill({ json: {
        company, evaluations: [], notes: [], decisions: [], tasks: [task], ratings: [],
      } });
      if (path.endsWith("/members")) return route.fulfill({ json: { members: [
        { user_id: "member-1", display_name: "Partner One", role: "member" },
        { user_id: "member-2", display_name: "Partner Two", role: "member" },
      ] } });
      if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
      if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
      if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
      if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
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
    await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const tasks = page.getByRole("region", { name: "Diligence tasks" });
    await expect(tasks).toContainText("Validate design partners");
    await tasks.getByRole("button", { name: "Edit task" }).click();
  }

  const [firstPage, secondPage] = pages;
  const firstTasks = firstPage.getByRole("region", { name: "Diligence tasks" });
  const secondTasks = secondPage.getByRole("region", { name: "Diligence tasks" });
  const firstForm = firstTasks.locator(".company-task-edit-form");
  const secondForm = secondTasks.locator(".company-task-edit-form");
  const firstTitle = "Validate pilots with partner interviews";
  const secondTitle = "Recheck design partner commitment";
  await firstForm.getByLabel("Task title").fill(firstTitle);
  await firstForm.getByLabel("Context").fill("Partner one confirmed three interviews.");
  await secondForm.getByLabel("Task title").fill(secondTitle);
  await secondForm.getByLabel("Context").fill("Partner two found one pilot is inactive.");
  await firstForm.getByRole("button", { name: "Save task changes" }).click();
  await expect(firstTasks).toContainText(firstTitle);

  await secondForm.getByRole("button", { name: "Save task changes" }).click();
  const conflict = secondTasks.getByRole("group", { name: "Resolve task edit conflict" });
  await expect(conflict).toContainText(firstTitle);
  await expect(conflict).toContainText(secondTitle);
  await expect(secondForm.getByLabel("Task title")).toHaveValue(secondTitle);
  await secondForm.getByRole("button", { name: "Apply my edits to latest version" }).click();
  await expect(secondTasks).toContainText(secondTitle);
  expect(task.version).toBe(3);

  await firstPage.reload();
  await firstPage.getByRole("tab", { name: "Notes and decisions" }).click();
  await expect(firstPage.getByRole("region", { name: "Diligence tasks" })).toContainText(secondTitle);
  await Promise.all(contexts.map((context) => context.close()));
});
