import { expect, test } from "@playwright/test";

const organization = { id: "org-dossier-role", name: "Dossier Role Fund" };
const company = {
  company_id: "company-dossier-role", name: "Meridian Bio", website_url: null,
  sector: "Biotech", stage: "Seed", pipeline_stage: "diligence", geography: "Pune",
  updated_at: "2026-11-16T12:00:00Z",
};

test("members can add shared dossier notes and ratings that viewers can only read", async ({ page }) => {
  let role = "member";
  let notes: Array<{ note_id: string; body: string; author_id: string; created_at: string }> = [];
  let ratings: Array<{ rating_id: string; rater_user_id: string; rater_name: string; rater_email: string; score: number; rationale: string; version: number; updated_at: string }> = [];
  let noteWrites = 0;
  let ratingWrites = 0;

  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/companies/company-dossier-role/notes") && request.method() === "POST") {
      noteWrites += 1;
      const body = request.postDataJSON() as { body: string };
      const note = { note_id: "note-member", body: body.body, author_id: "user:member", created_at: "2026-11-16T12:05:00Z" };
      notes = [note];
      return route.fulfill({ status: 201, json: { note } });
    }
    if (path.endsWith("/companies/company-dossier-role/rating") && request.method() === "PUT") {
      ratingWrites += 1;
      const body = request.postDataJSON() as { score: number; rationale: string };
      const rating = { rating_id: "rating-member", rater_user_id: "member", rater_name: "Member", rater_email: "partner@vcbrain.internal", score: body.score, rationale: body.rationale, version: 1, updated_at: "2026-11-16T12:06:00Z" };
      ratings = [rating];
      return route.fulfill({ status: 201, json: { rating } });
    }
    if (path.endsWith("/companies/company-dossier-role")) return route.fulfill({ json: {
      company: { ...company, profile: {}, version: 1 }, evaluations: [], notes, decisions: [], tasks: [], ratings,
    } });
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

  await page.goto("/");
  await page.getByRole("textbox", { name: "Search company names" }).fill("Meridian");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Meridian Bio/ }).click();

  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const notesRegion = page.getByRole("region", { name: "Shared company notes" });
  await notesRegion.getByLabel("Add a shared note").fill("Three design partners confirmed active pilots.");
  await notesRegion.getByRole("button", { name: "Add note" }).click();
  await expect(notesRegion).toContainText("Three design partners confirmed active pilots.");
  expect(noteWrites).toBe(1);

  await page.getByRole("tab", { name: "Overview" }).click();
  const ratingRegion = page.getByRole("region", { name: "Team conviction ratings" });
  await ratingRegion.getByLabel("My rating").selectOption("4");
  await ratingRegion.getByLabel("Rationale").fill("Strong early customer pull.");
  await ratingRegion.getByRole("button", { name: "Add my rating" }).click();
  await expect(ratingRegion).toContainText("4/5");
  await expect(ratingRegion).toContainText("Strong early customer pull.");
  expect(ratingWrites).toBe(1);

  role = "viewer";
  await page.goto("/?organizationId=org-dossier-role&company=company-dossier-role");
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const viewerNotes = page.getByRole("region", { name: "Shared company notes" });
  await expect(viewerNotes).toContainText("Three design partners confirmed active pilots.");
  await expect(viewerNotes.getByLabel("Add a shared note")).toHaveCount(0);
  await expect(viewerNotes.getByRole("button", { name: "Add note" })).toHaveCount(0);
  await page.getByRole("tab", { name: "Overview" }).click();
  const viewerRatings = page.getByRole("region", { name: "Team conviction ratings" });
  await expect(viewerRatings).toContainText("Strong early customer pull.");
  await expect(viewerRatings).toContainText("Viewer access is read-only");
  await expect(viewerRatings.getByRole("button", { name: /Add my rating|Update my rating/ })).toHaveCount(0);
  await expect(viewerRatings.getByLabel("My rating")).toHaveCount(0);
  expect(noteWrites).toBe(1);
  expect(ratingWrites).toBe(1);
});
