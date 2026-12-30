import { expect, test } from "@playwright/test";

const organization = { id: "org-ai-test", name: "Signal Ventures" };

test("members can run natural-language search and use grounded Investor Chat; viewers are read-only", async ({ page }) => {
  let role = "member";
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    if (path.endsWith("/companies/nl-search")) {
      return route.fulfill({
        json: {
          query: url.searchParams.get("q") || "",
          status: "ai_parsed",
          parsed_filters: { sector: "AI", geography: "Berlin", stage: "Seed", pipeline_stage: "diligence", keywords: ["signal"] },
          results: [{ company_id: "comp-1", name: "Signal Works", sector: "AI", stage: "Seed", geography: "Berlin" }],
        },
      });
    }
    if (path.endsWith("/companies/comp-1/chat") && req.method() === "GET") {
      return route.fulfill({ json: { company_id: "comp-1", messages: [], max_messages: 100 } });
    }
    if (path.endsWith("/companies/comp-1/chat") && req.method() === "POST") {
      const body = req.postDataJSON() as { question: string };
      return route.fulfill({
        status: 201,
        json: {
          company_id: "comp-1",
          replayed: false,
          messages: [
            { message_id: "m-u1", role: "user", author_user_id: "user:partner@fund.vc", content: body.question, reasoning_steps: [], cited_evidence_ids: [], provider_status: "available", created_at: "2026-12-03T12:00:00Z" },
            { message_id: "m-a1", role: "assistant", author_user_id: null, content: "Deck p.2 reports $1.2M ARR. Final judgment stays with the partner.", reasoning_steps: [{ label: "Reading stored evidence", content: "Matched Deck p.2 excerpt." }], cited_evidence_ids: ["ev-12345678"], provider_status: "available", created_at: "2026-12-03T12:00:01Z" },
          ],
        },
      });
    }
    if (path.endsWith("/companies/comp-1")) {
      return route.fulfill({
        json: {
          company: { company_id: "comp-1", name: "Signal Works", website_url: null, sector: "AI", stage: "Seed", pipeline_stage: "diligence", geography: "Berlin", updated_at: "2026-12-03T12:00:00Z", profile: {}, version: 1 },
          evaluations: [],
          notes: [],
          decisions: [],
          tasks: [],
          ratings: [],
        },
      });
    }
    if (path.endsWith("/tracked-metrics")) return route.fulfill({ json: { metrics: [] } });
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [{ company_id: "comp-1", name: "Signal Works", website_url: null, sector: "AI", stage: "Seed", pipeline_stage: "diligence", geography: "Berlin", updated_at: "2026-12-03T12:00:00Z" }], next_cursor: null } });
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
  await page.getByRole("tab", { name: "Ask in words" }).click();
  await page.getByLabel("Natural-language company query").fill("Berlin AI seed startups in diligence");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Sector: AI")).toBeVisible();
  await expect(page.getByText("Location: Berlin")).toBeVisible();

  await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Investor Chat/ })).toBeVisible();
  await page.getByLabel(/Ask a grounded question about Signal Works/).fill("What is their ARR?");
  await page.getByLabel(/stored dossier excerpts and this question may be sent/).check();
  await page.getByRole("button", { name: "Ask Investor Chat" }).click();
  await expect(page.getByText("Deck p.2 reports $1.2M ARR.")).toBeVisible();
  await expect(page.getByText("Evidence ev-12345")).toBeVisible();

  // Viewer role sees read-only notice and no submit button
  role = "viewer";
  await page.goto("/?company=comp-1");
  await expect(page.getByText("Viewer access · read-only conversation history.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask Investor Chat" })).toHaveCount(0);
});
