import { expect, test } from "@playwright/test";

const organization = { id: "org-mobile-recovery", name: "Mobile Recovery Fund" };

async function openWorkspace(page: import("@playwright/test").Page) {
  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "member" },
  }));
  await page.route("**/api/vc/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
}

test("mobile intake upload retry preserves the form and selected deck", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await openWorkspace(page);
  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a company" });
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("Mobile Recovery Labs");
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "mobile-deck.txt", mimeType: "text/plain", buffer: Buffer.from("Mobile recovery fixture"),
  });
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await page.route("**/api/vc/api/v1/intake/upload**", (route) => route.fulfill({
    status: 503, json: { detail: "Intake service is temporarily unavailable." },
  }));

  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(dialog.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(dialog.getByLabel("Founder name")).toHaveValue("Avery Founder");
  await expect(dialog.getByLabel("Company name")).toHaveValue("Mobile Recovery Labs");
  await expect(dialog.getByText("mobile-deck.txt (0.0 MB)")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Save and queue" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("mobile deck review keeps OCR context and original-page retry reachable without overflow", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const company = { company_id: "mobile-deck-company", name: "Mobile Deck Co", updated_at: "2026-11-16T12:00:00Z", version: 1 };
  await openWorkspace(page);
  await page.route("**/api/vc/api/v1/companies/search**", (route) => route.fulfill({
    json: { results: [company], next_cursor: null },
  }));
  await page.route("**/api/vc/api/v1/companies/mobile-deck-company**", (route) => route.fulfill({ json: {
    company: { ...company, website_url: null, sector: "Climate", stage: "Seed", pipeline_stage: "Diligence", geography: "Berlin", profile: {} },
    evaluations: [{ evaluation_id: "mobile-eval", run_number: 1, status: "succeeded", result: {}, created_at: "2026-11-16T12:00:00Z", completed_at: null, evidence: [],
      claims: [{ claim_id: "mobile-claim", claim_text: "The pilot reached 40 customers.", source_kind: "deck", status: "unverified", model_confidence: 0.7, source_artifact_id: "mobile-artifact", source_page_number: 2, evidence_references: [{ evidence_id: "mobile-evidence", supporting_excerpt: "40 pilot customers" }] }],
      artifacts: [{ artifact_id: "mobile-artifact", artifact_type: "deck", filename: "pilot.pdf", content_type: "application/pdf", byte_size: 100, sha256: "hash", page_count: 2 }] }],
    notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.route("**/api/vc/api/v1/artifacts/mobile-artifact/pages?*", (route) => route.fulfill({ json: { pages: [
    { page_number: 1, text: "Overview", extraction_method: "text" },
    { page_number: 2, text: "40 pilot customers", extraction_method: "ocr" },
  ] } }));
  let links = 0;
  await page.route("**/api/vc/api/v1/artifacts/mobile-artifact/download?*", (route) => {
    links += 1;
    return links === 1
      ? route.fulfill({ status: 503, json: { detail: "Secure link service unavailable." } })
      : route.fulfill({ json: { download_url: "https://private.example/pilot.pdf?signature=short-lived" } });
  });

  await page.getByRole("textbox", { name: "Search company names" }).fill("mobile");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Mobile Deck Co/ }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await page.getByRole("button", { name: "Open deck page 2" }).click();
  const review = page.getByRole("region", { name: "Deck evidence for pilot.pdf" });
  await expect(review.getByText("OCR text, verify against original")).toBeVisible();
  await review.getByRole("button", { name: "Load original page 2" }).click();
  await expect(review.getByRole("alert")).toContainText("Secure link service unavailable.");
  await review.getByRole("button", { name: "Retry secure link" }).click();
  await expect(review.getByTitle("Original PDF, page 2")).toHaveAttribute("src", /#page=2$/);
  await expect(review.getByRole("link", { name: "Open page 2 in new tab" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
