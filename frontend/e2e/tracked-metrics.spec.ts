import { expect, test } from "@playwright/test";

const organization = { id: "org-metrics", name: "Metrics Fund" };
const company = {
  company_id: "company-metrics", name: "Meridian Bio", website_url: null, sector: "Biotech",
  stage: "Seed", pipeline_stage: "diligence", geography: "Pune", updated_at: "2026-11-17T12:00:00Z",
};
const evidence = {
  evidence_id: "evidence-metrics", source_name: "Investor update", source_url: "https://example.org/update",
  excerpt: "The company reports 110 active users in October.", provenance: "retrieved_observation",
  observed_at: "2026-11-17T12:00:00Z",
};
type MetricFixture = {
  metric_id: string;
  name: string;
  unit: string;
  threshold_direction: string;
  threshold_value: number | string;
  active: boolean;
  version: number;
  observations: Array<Record<string, unknown>>;
};

test("records evidence-linked metric observations and reviews a threshold crossing", async ({ page }) => {
  let metrics: MetricFixture[] = [];
  let observationAttempts = 0;
  const observationIdempotencyKeys: string[] = [];
  let reviewAttempts = 0;
  const reviewNotes: string[] = [];
  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "member" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/company-metrics")) return route.fulfill({ json: {
      company: { ...company, profile: {}, version: 1 },
      evaluations: [{ evaluation_id: "evaluation-metrics", run_number: 1, status: "succeeded", result: {},
        created_at: "2026-11-17T12:00:00Z", evidence: [evidence], claims: [], artifacts: [] }],
      notes: [], decisions: [], tasks: [], ratings: [],
    } });
    if (path.endsWith("/companies/company-metrics/tracked-metrics") && request.method() === "POST") {
      const body = request.postDataJSON() as { name: string; unit: string; threshold_direction: string; threshold_value: string };
      metrics = [{ metric_id: "metric-users", name: body.name, unit: body.unit,
        threshold_direction: body.threshold_direction, threshold_value: body.threshold_value,
        active: true, version: 1, observations: [{
          observation_id: "baseline-users", value: 90, observed_on: "2026-09-01", evidence_id: "baseline-evidence",
          supporting_excerpt: "The company reports 90 active users in August.", submitted_by: "user-a", submitter_name: "Analyst",
          review_status: "accepted", reviewed_by: "user-a", reviewer_name: "Partner", reviewed_at: "2026-09-02",
          review_note: "", threshold_crossed: false, previous_value: null, source_name: "August update",
          source_url: null, provenance: "retrieved_observation",
        }] }];
      return route.fulfill({ status: 201, json: { metric: metrics[0] } });
    }
    if (path.endsWith("/tracked-metrics/metric-users/observations") && request.method() === "POST") {
      observationAttempts += 1;
      expect(request.headers()["idempotency-key"]).toBeTruthy();
      observationIdempotencyKeys.push(request.headers()["idempotency-key"]);
      expect(request.postDataJSON()).toMatchObject({ value: "110", evidence_id: "evidence-metrics" });
      if (observationAttempts === 1) {
        return route.fulfill({ status: 503, json: { detail: "Metric service is temporarily unavailable." } });
      }
      metrics[0].observations.unshift({
        observation_id: "observation-users", value: 110, observed_on: "2026-10-01", evidence_id: "evidence-metrics",
        supporting_excerpt: "The company reports 110 active users in October.", submitted_by: "user-b", submitter_name: "Analyst",
        review_status: "pending", reviewed_by: null, reviewer_name: "", reviewed_at: null,
        review_note: "", threshold_crossed: false, previous_value: null, source_name: "Investor update",
        source_url: evidence.source_url, provenance: "retrieved_observation",
      });
      return route.fulfill({ status: 201, json: { observation_id: "observation-users", review_status: "pending", replayed: false } });
    }
    if (path.endsWith("/observations/observation-users/review")) {
      reviewAttempts += 1;
      const reviewBody = request.postDataJSON() as { status: string; note: string };
      reviewNotes.push(reviewBody.note);
      expect(reviewBody).toMatchObject({ status: "accepted", note: "Confirmed against October investor update." });
      if (reviewAttempts === 1) {
        return route.fulfill({ status: 503, json: { detail: "Review service is temporarily unavailable." } });
      }
      metrics[0].observations[0] = { ...metrics[0].observations[0], review_status: "accepted",
        reviewed_by: "user-partner", reviewer_name: "Partner", reviewed_at: "2026-11-17T12:00:00Z",
        review_note: reviewBody.note, threshold_crossed: true, previous_value: 90 };
      return route.fulfill({ json: { observation_id: "observation-users", review_status: "accepted", threshold_crossed: true } });
    }
    if (path.endsWith("/companies/company-metrics/tracked-metrics")) return route.fulfill({ json: { tracked_metrics: metrics } });
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-17T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });

  await page.goto("/?organizationId=org-metrics&company=company-metrics");
  const panel = page.getByRole("region", { name: "Tracked company metrics" });
  await expect(panel).toBeVisible();
  await panel.getByLabel("Metric name").fill("Monthly active users");
  await panel.getByLabel("Unit").fill("users");
  await panel.getByLabel("Threshold").fill("100");
  await panel.getByRole("button", { name: "Add tracked metric" }).click();
  await expect(panel).toContainText("first accepted observation will establish the baseline");
  await expect(panel).toContainText("Monthly active users");
  await panel.locator(".tracked-metric-forms form").nth(1).locator("select").first().selectOption("metric-users");
  await panel.getByLabel("Value").fill("110");
  await panel.getByLabel("Observed on").fill("2026-10-01");
  await panel.getByLabel("Stored evidence").selectOption("evidence-metrics");
  await panel.getByRole("button", { name: "Submit for review" }).click();
  await expect(panel.getByRole("alert")).toContainText("Metric service is temporarily unavailable.");
  await expect(panel.getByRole("spinbutton", { name: "Value" })).toHaveValue("110");
  await expect(panel.getByLabel("Observed on")).toHaveValue("2026-10-01");
  await expect(panel.getByLabel("Exact supporting excerpt")).toHaveValue(evidence.excerpt);
  await panel.getByRole("button", { name: "Submit for review" }).click();
  await expect(panel).toContainText("Observation saved for human review");
  await expect(panel).toContainText("The company reports 110 active users in October.");
  await panel.getByLabel("Review note (optional)").fill("Confirmed against October investor update.");
  await panel.getByRole("button", { name: "Accept observation" }).click();
  await expect(panel.getByRole("alert")).toContainText("Review service is temporarily unavailable.");
  await expect(panel.getByLabel("Review note (optional)")).toHaveValue("Confirmed against October investor update.");
  await panel.getByRole("button", { name: "Accept observation" }).click();
  await expect(panel).toContainText("Threshold crossed · 90 → 110 users");
  await expect(panel).toContainText("Confirmed against October investor update.");
  expect(observationAttempts).toBe(2);
  expect(observationIdempotencyKeys[1]).toBe(observationIdempotencyKeys[0]);
  expect(reviewAttempts).toBe(2);
  expect(reviewNotes).toEqual([
    "Confirmed against October investor update.",
    "Confirmed against October investor update.",
  ]);
});

test("keeps tracked metrics read-only for viewers", async ({ page }) => {
  const readonlyMetric: MetricFixture = {
    metric_id: "metric-users", name: "Monthly active users", unit: "users", threshold_direction: "above",
    threshold_value: 100, active: true, version: 1,
    observations: [{
      observation_id: "accepted-users", value: 90, observed_on: "2026-09-01", evidence_id: "evidence-metrics",
      supporting_excerpt: "The company reports 90 active users in August.", submitted_by: "user-a", submitter_name: "Analyst",
      review_status: "accepted", reviewed_by: "user-a", reviewer_name: "Partner", reviewed_at: "2026-09-02",
      review_note: "Checked against update", threshold_crossed: false, previous_value: null,
      source_name: "August update", source_url: evidence.source_url, provenance: "retrieved_observation",
    }],
  };
  await page.route("**/api/organizations**", (route) => route.fulfill({
    json: { organization, organizations: [organization], role: "viewer" },
  }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/company-metrics")) return route.fulfill({ json: {
      company: { ...company, profile: {}, version: 1 }, evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
    } });
    if (path.endsWith("/companies/company-metrics/tracked-metrics")) return route.fulfill({ json: { tracked_metrics: [readonlyMetric] } });
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-17T12:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/?organizationId=org-metrics&company=company-metrics");
  const panel = page.getByRole("region", { name: "Tracked company metrics" });
  await expect(panel).toBeVisible();
  await expect(panel).toContainText("Monthly active users");
  await expect(panel).toContainText("The company reports 90 active users in August.");
  await expect(panel).toContainText("Checked against update");
  await expect(panel.getByLabel("Metric name")).toHaveCount(0);
  await expect(panel.getByLabel("Value")).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "Accept observation" })).toHaveCount(0);
  await expect(panel).toContainText("Viewer access is read-only");
});
