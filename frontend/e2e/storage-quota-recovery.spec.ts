import { expect, test } from "@playwright/test";

const organization = { id: "org-storage-quota", name: "Storage Quota Fund" };
const company = {
  company_id: "quota-existing", name: "Existing Venture", website_url: null,
  sector: "Climate", stage: "Seed", pipeline_stage: "diligence", geography: "Berlin",
  updated_at: "2026-11-17T12:00:00Z",
};

test("storage exhaustion preserves intake and keeps existing diligence accessible", async ({ page }) => {
  let rejectedUploads = 0;
  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "member" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({
      json: { results: [company], next_cursor: null },
    });
    if (path.endsWith("/companies/quota-existing")) return route.fulfill({ json: {
      company: { ...company, profile: {}, version: 1 },
      evaluations: [{
        evaluation_id: "existing-evaluation", run_number: 1, status: "succeeded", result: {},
        created_at: "2026-11-17T10:00:00Z", completed_at: "2026-11-17T10:01:00Z",
        evidence: [{
          evidence_id: "existing-evidence", source_name: "Customer interview notes", source_url: null,
          excerpt: "Two design partners are using the prototype weekly.", provenance: "human_review",
          observed_at: "2026-11-16T12:00:00Z",
        }],
        claims: [{
          claim_id: "existing-claim", claim_text: "Two design partners use the prototype weekly.",
          source_kind: "retrieved_observation", status: "supported", model_confidence: 0.92,
          evidence_references: [{ evidence_id: "existing-evidence", supporting_excerpt: "Two design partners are using the prototype weekly." }],
        }],
        artifacts: [],
      }],
      notes: [], decisions: [], tasks: [], ratings: [],
    } });
    if (path.endsWith("/intake/upload")) {
      rejectedUploads += 1;
      expect(request.method()).toBe("POST");
      return route.fulfill({ status: 507, json: {
        detail: {
          code: "storage_quota_exceeded",
          message: "Private deck storage is full. Ask an administrator to raise the cap or remove unused decks.",
        },
      } });
    }
    if (path.endsWith("/tracked-metrics")) return route.fulfill({ json: { tracked_metrics: [] } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: {
      daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 1024, spending_enabled: false,
    } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: {
      generated_at: "2026-11-17T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0,
      storage: { used_bytes: 1024, reserved_bytes: 0, limit_bytes: 1024 },
    } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  await page.getByRole("textbox", { name: "Search company names" }).fill("Existing Venture");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Existing Venture/ }).click();
  await expect(page.getByRole("heading", { name: "Existing Venture" })).toBeVisible();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await expect(page.getByText("Two design partners are using the prototype weekly.", { exact: true }).first()).toBeVisible();

  await page.getByRole("button", { name: "Add company" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a company" });
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("New Solar Venture");
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "new-solar-deck.txt", mimeType: "text/plain", buffer: Buffer.from("A small synthetic deck."),
  });
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();

  await expect(dialog.getByRole("alert")).toContainText("Private deck storage is full.");
  await expect(dialog.getByRole("alert")).toContainText("Ask an administrator to raise the cap or remove unused decks.");
  await expect(dialog.getByLabel("Founder name")).toHaveValue("Avery Founder");
  await expect(dialog.getByLabel("Company name")).toHaveValue("New Solar Venture");
  await expect(dialog.getByText("new-solar-deck.txt (0.0 MB)")).toBeVisible();
  expect(rejectedUploads).toBe(1);

  await dialog.getByRole("button", { name: "Close intake" }).click();
  await expect(page.getByRole("heading", { name: "Existing Venture" })).toBeVisible();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await expect(page.getByText("Two design partners are using the prototype weekly.", { exact: true }).first()).toBeVisible();
});
