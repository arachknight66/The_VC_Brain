import { expect, test } from "@playwright/test";

const organization = { id: "org-e2e", name: "E2E Investment Team" };

test("keeps explicit guest review access on loopback and rejects a public forwarded host", async ({ page }) => {
  for (const forwardedHost of ["preview.example.com", "attacker@localhost"]) {
    await page.setExtraHTTPHeaders({ "x-forwarded-host": forwardedHost });
    await page.goto("/");
    await expect(page.locator(".landing-shell")).toBeVisible();
    await expect(page.locator(".product-shell")).toHaveCount(0);
    await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("link", { name: /Continue with Google/ })).toBeVisible();
  }
});

test("keeps invitation recovery after an email mismatch and removes the token from browser history", async ({ page }) => {
  const token = "invite-token-" + "x".repeat(32);
  let attempts = 0;
  await page.route("**/api/vc/api/v1/invitations/accept?*", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(JSON.parse(route.request().postData() || "{}")).toEqual({ token });
    attempts += 1;
    if (attempts === 1) {
      return route.fulfill({ status: 400, json: { detail: "Invitation is invalid for this Google account." } });
    }
    return route.fulfill({ json: { organization_id: organization.id, role: "member", status: "accepted" } });
  });

  await page.goto(`/accept-invitation?organizationId=${organization.id}&token=${encodeURIComponent(token)}`);
  await expect(page.getByRole("heading", { name: "Join your investment team" })).toBeVisible();
  await expect.poll(() => new URL(page.url()).search).toBe("");
  await page.getByRole("button", { name: "Accept invitation" }).click();
  await expect(page.locator(".invite-card [role=alert]")).toContainText("invalid for this Google account");
  await expect(page.getByText(/partner@vcbrain\.internal/)).toBeVisible();

  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".invite-card [role=status]")).toContainText("You’re in.");
  expect(attempts).toBe(2);
});

async function openSettings(page: import("@playwright/test").Page, section: string) {
  await page.getByRole("complementary", { name: "Workspace navigation" }).getByRole("button", { name: /^Settings/ }).click();
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: section }).click();
}

async function openEmptyWorkspace(page: import("@playwright/test").Page, initialSignals: Array<Record<string, unknown>> = [], role = "admin", beforeNavigate?: () => Promise<unknown>) {
  await page.route("**/api/organizations**", async (route) => {
    await route.fulfill({
      json: { organization, organizations: [organization], role },
    });
  });
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: initialSignals } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: {
      generated_at: "2026-11-15T12:00:00Z",
      queue: { queued: 2, running: 1, awaiting_review: 1, failed_last_7d: 3, oldest_queued_seconds: 125 },
      provider_usage_30d: { settled_usd: 4.25 },
      provider_usage_outstanding: { reserved_usd: 0.8 },
      provider_reviews_pending: 1,
      storage: { used_bytes: 1024 * 1024, reserved_bytes: 256 * 1024, limit_bytes: 4 * 1024 * 1024 },
    } });
    return route.fulfill({ json: {} });
  });
  await beforeNavigate?.();
  await page.goto("/");
  await expect(page.getByRole("heading", { name: role === "viewer" ? "Your team’s research will show up here." : "Start with one company you’re curious about." })).toBeVisible();
}


test("shows organization export controls only to administrators", async ({ page }) => {
  await openEmptyWorkspace(page, [], "member");
  await expect(page.getByRole("button", { name: "Export organization data" })).toHaveCount(0);
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role: "viewer" } }));
  await page.reload();
  await expect(page.getByRole("button", { name: "Export organization data" })).toHaveCount(0);
});

test("lets administrators change access, recover a pending invitation, and revoke a teammate", async ({ page }) => {
  let members = [
    { user_id: "admin-1", display_name: "Fund Admin", email: "admin@example.com", role: "admin" },
    { user_id: "member-1", display_name: "Research Partner", email: "partner@example.com", role: "member" },
  ];
  let invitations = [{ invitation_id: "invite-1", email: "new@example.com", role: "viewer", status: "pending", expires_at: "2026-12-01T12:00:00Z" }];
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/members/member-1") && request.method() === "PATCH") {
      const body = JSON.parse(request.postData() || "{}");
      members = members.map((item) => item.user_id === "member-1" ? { ...item, role: body.role } : item);
      return route.fulfill({ json: { user_id: "member-1", role: body.role } });
    }
    if (path.endsWith("/members/member-1") && request.method() === "DELETE") {
      members = members.filter((item) => item.user_id !== "member-1");
      return route.fulfill({ json: { user_id: "member-1", status: "revoked" } });
    }
    if (path.endsWith("/invitations/invite-1") && request.method() === "DELETE") {
      invitations = invitations.map((item) => ({ ...item, status: "revoked" }));
      return route.fulfill({ json: { invitation_id: "invite-1", status: "revoked" } });
    }
    if (path.endsWith("/members")) return route.fulfill({ json: { members } });
    if (path.endsWith("/invitations")) return route.fulfill({ json: { invitations } });
    return route.fallback();
  });
  await openSettings(page, "Team");
  const role = page.getByLabel("Role for partner@example.com");
  await expect(role).toHaveValue("member");
  await role.selectOption("viewer");
  await expect(role).toHaveValue("viewer");
  await expect(page.getByRole("status")).toContainText("now a viewer");
  await page.getByRole("button", { name: "Revoke link" }).click();
  await expect(page.locator(".product-team-access")).toContainText("revoked");
  await page.locator(".team-access-list article").filter({ hasText: "partner@example.com" }).getByRole("button", { name: "Remove access" }).click();
  await expect(page.locator(".team-access-confirm")).toContainText("Revoke access?");
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.locator(".product-team-access")).toContainText("access was revoked");
  await expect(page.getByLabel("Role for partner@example.com")).toHaveCount(0);
});

test("lets viewers reopen shared Decision Lab scenarios without save or delete controls", async ({ page }) => {
  await openEmptyWorkspace(page, [], "viewer");
  await page.route("**/decision-scenarios?*", (route) => route.fulfill({ json: { scenarios: [{
    scenario_id: "scenario-shared-readonly", name: "Evidence first · IC prep",
    assumptions: { conviction_weight: 25 }, company_ids: [], version: 3,
    created_by: "user:partner@example.invalid", updated_at: "2026-11-16T12:00:00Z",
  }] } }));
  await page.getByRole("button", { name: "Decision Lab", exact: true }).click();
  await expect(page.locator(".shared-scenario-list")).toContainText("Evidence first · IC prep");
  await expect(page.getByLabel("Scenario name")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Save shared/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Delete shared scenario/ })).toHaveCount(0);
  await page.locator(".shared-scenario-list li > button:first-child").click();
  await expect(page.getByLabel("Team conviction weight")).toHaveValue("25");
  await expect(page.getByRole("status")).toContainText("Loaded shared scenario");
});

test("recovers shared scenarios after the initial request fails", async ({ page }) => {
  let attempts = 0;
  await openEmptyWorkspace(page, [], "admin", () => page.route("**/api/vc/api/v1/decision-scenarios**", (route) => {
    attempts += 1;
    // React Strict Mode mounts effects twice in the dev server used by this suite.
    return attempts <= 2
      ? route.fulfill({ status: 503, json: { detail: "Scenario service is temporarily unavailable." } })
      : route.fulfill({ json: { scenarios: [{
        scenario_id: "scenario-recovered", name: "Recovered mix", assumptions: { conviction_weight: 45 }, company_ids: [], version: 1,
        updated_at: "2026-11-16T12:00:00Z",
      }] } });
  }));
  await page.getByRole("button", { name: "Decision Lab", exact: true }).click();
  await expect(page.locator(".scenario-feedback[role=alert]")).toContainText("Scenario service is temporarily unavailable.");
  await page.getByRole("button", { name: "Retry shared scenarios" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".shared-scenario-list")).toContainText("Recovered mix");
  await expect(page.locator(".scenario-feedback[role=alert]")).toHaveCount(0);
  expect(attempts).toBe(3);
});

test("retries a failed organization export and downloads the completed archive", async ({ page }) => {
  await openEmptyWorkspace(page);
  const createKeys: string[] = [];
  let createCount = 0;
  await page.route("**/api/vc/api/v1/organization-exports*", async (route) => {
    expect(route.request().method()).toBe("POST");
    const key = route.request().headers()["idempotency-key"];
    expect(key).toBeTruthy();
    createKeys.push(key);
    createCount += 1;
    return route.fulfill({ status: 202, json: { job_id: `org-export-${createCount}`, status: "queued" } });
  });
  await page.route("**/api/vc/api/v1/organization-exports/org-export-1**", (route) => route.fulfill({ json: {
    job_id: "org-export-1", status: "failed", current_stage: "archive", failure: { code: "storage_unavailable", detail: "Private storage is temporarily unavailable." }, progress: 1,
  } }));
  await page.route("**/api/vc/api/v1/organization-exports/org-export-2**", (route) => route.fulfill({ json: {
    job_id: "org-export-2", status: "succeeded", current_stage: "complete", failure: null, progress: 1,
    download_url: "https://private.example/export.zip?token=secret",
  } }));
  await openSettings(page, "Export and delete");
  const button = page.getByRole("button", { name: "Export organization data" });
  await expect(button).toBeVisible();
  await button.click();
  await expect(page.locator(".product-organization-export [role=alert]")).toContainText("Private storage is temporarily unavailable.");
  await page.getByRole("button", { name: "Retry export" }).click();
  await expect(page.getByRole("link", { name: "Download organization export" })).toHaveAttribute("href", /private\.example\/export\.zip/);
  await page.getByRole("button", { name: "Refresh download link" }).click();
  await expect(page.getByRole("link", { name: "Download organization export" })).toHaveAttribute("href", /private\.example\/export\.zip/);
  expect(createKeys).toHaveLength(2);
  expect(createKeys[0]).not.toBe(createKeys[1]);
  await expect(page.locator("body")).not.toContainText("token=secret");
});

test("restores an in-flight organization export after a browser reload", async ({ page }) => {
  await openEmptyWorkspace(page);
  let statusRequests = 0;
  let reloaded = false;
  await page.route("**/api/vc/api/v1/organization-exports?*", (route) => route.fulfill({
    status: 202, json: { job_id: "org-export-resume", status: "queued" },
  }));
  await page.route("**/api/vc/api/v1/organization-exports/org-export-resume?*", (route) => {
    statusRequests += 1;
    return route.fulfill({ json: !reloaded ? {
      job_id: "org-export-resume", status: "running", current_stage: "archive", progress: 0.4,
    } : {
      job_id: "org-export-resume", status: "succeeded", current_stage: "complete", progress: 1,
      download_url: "https://private.example/resumed.zip?token=secret",
    } });
  });
  await openSettings(page, "Export and delete");
  await page.getByRole("button", { name: "Export organization data" }).click();
  await expect(page.locator(".organization-export-progress")).toContainText("Exporting, archive");
  expect(await page.evaluate(() => window.sessionStorage.getItem("vc-brain:organization-export:org-e2e"))).toBe("org-export-resume");

  reloaded = true;
  await page.reload();
  expect(await page.evaluate(() => window.sessionStorage.getItem("vc-brain:organization-export:org-e2e"))).toBe("org-export-resume");
  await expect.poll(() => statusRequests).toBeGreaterThanOrEqual(2);
  await expect(page.getByRole("link", { name: "Download organization export" })).toHaveAttribute("href", /private\.example\/resumed\.zip/);
  expect(statusRequests).toBeGreaterThanOrEqual(2);
  await expect(page.locator("body")).not.toContainText("token=secret");
});

test("lets an administrator cancel a queued organization export", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/organization-exports?*", (route) => route.fulfill({ status: 202, json: { job_id: "org-export-cancel", status: "queued" } }));
  await page.route("**/api/vc/api/v1/organization-exports/org-export-cancel?*", (route) => route.fulfill({ json: {
    job_id: "org-export-cancel", status: "running", current_stage: "snapshot", progress: 0.2, failure: null,
  } }));
  let cancelRequest = false;
  await page.route("**/api/vc/api/v1/jobs/org-export-cancel?*", async (route) => {
    if (route.request().method() === "DELETE") {
      cancelRequest = true;
      return route.fulfill({ status: 204 });
    }
    return route.continue();
  });
  await openSettings(page, "Export and delete");
  await page.getByRole("button", { name: "Export organization data" }).click();
  const cancelButton = page.getByRole("button", { name: "Cancel export" });
  await expect(cancelButton).toBeVisible();
  await cancelButton.click();
  await expect(page.locator(".organization-export-cancelled")).toContainText("Cancelled");
  expect(cancelRequest).toBe(true);
  await expect(page.getByRole("link", { name: "Download organization export" })).toHaveCount(0);
});

test("shows persisted review state after cancelling an evaluation with uncertain provider work", async ({ page }) => {
  await openEmptyWorkspace(page);
  const evaluationId = "evaluation-cancel-review";
  const running = {
    job_id: evaluationId, job_type: "evaluation", status: "running", current_stage: "market_analysis",
    failure: null, created_at: new Date().toISOString(), started_at: new Date().toISOString(), completed_at: null,
    stages: [{ stage: "market_analysis", status: "running", failure_code: null }], progress: 0.4, recovery_actions: ["cancel"],
  };
  const awaitingReview = {
    ...running, status: "awaiting_review", failure: { code: "provider_outcome_uncertain", detail: "A provider response may have been lost. Review before retrying." },
    completed_at: new Date().toISOString(), recovery_actions: ["retry"],
  };
  await page.route("**/api/vc/api/v1/intake?*", (route) => route.fulfill({
    status: 202, json: { job_id: evaluationId, company_id: "company-cancel-review", evaluation_id: "evaluation-record" },
  }));
  let deleteReceived = false;
  await page.route(`**/api/vc/api/v1/jobs/${evaluationId}?*`, async (route) => {
    if (route.request().method() === "DELETE") {
      deleteReceived = true;
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: deleteReceived ? awaitingReview : running });
  });

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("Cancel Review Labs");
  await dialog.getByLabel("Or paste deck text").fill("A short deck for cancellation recovery.");
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(page.locator(".job-banner").getByRole("button", { name: "Cancel" })).toBeVisible();
  await page.locator(".job-banner").getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator(".job-banner")).toContainText("Awaiting Review");
  await expect(page.locator(".job-banner")).toContainText("A provider response may have been lost");
  await expect(page.locator(".job-banner").getByRole("button", { name: "Retry stages" })).toBeVisible();
});

test("refreshes sourcing cancellation state and explains a failed status refresh", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/scanners/run**", (route) => route.fulfill({
    status: 202, json: { job_id: "source-cancel-review", replayed: false, status: "queued" },
  }));
  await page.route("**/api/vc/api/v1/jobs/source-cancel-review?*", async (route) => {
    if (route.request().method() === "DELETE") return route.fulfill({ status: 204 });
    return route.fulfill({ status: 503, json: { detail: "Job status service is temporarily unavailable." } });
  });

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  await page.getByRole("textbox", { name: "Sourcing query" }).fill("climate software founders");
  await page.getByRole("button", { name: "Preview sources" }).click();
  const scan = page.locator(".sourcing-job");
  await expect(scan.getByRole("button", { name: "Cancel scan" })).toBeVisible();
  await scan.getByRole("button", { name: "Cancel scan" }).click();
  await expect(scan).toContainText("Cancelled");
  await expect(scan).toContainText("Cancellation was sent, but saved status could not be refreshed");
  await expect(scan.getByRole("button", { name: "Retry scan" })).toHaveCount(0);
});

test("shows the empty live workspace and clear first step", async ({ page }) => {
  await openEmptyWorkspace(page);
  await expect(page.getByText("This workspace is live and starts empty.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add a company" })).toBeVisible();
});

test("switches row spacing from the account menu and restores it after a reload", async ({ page }) => {
  await openEmptyWorkspace(page);
  const shell = page.locator(".product-shell");
  await expect(shell).toHaveAttribute("data-density", "comfortable");
  await page.getByLabel(/^Account menu for/).click();
  await page.getByRole("button", { name: "Use compact spacing" }).click();
  await expect(shell).toHaveAttribute("data-density", "compact");
  await page.reload();
  await expect(shell).toHaveAttribute("data-density", "compact");
});

test("respects reduced-motion preference in the live workspace", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openEmptyWorkspace(page);
  const primaryButton = page.getByRole("button", { name: "Add a company" });
  await expect(primaryButton).toBeVisible();
  await expect.poll(() => primaryButton.evaluate((element) => getComputedStyle(element).animationName)).toBe("none");
  await expect.poll(() => primaryButton.evaluate((element) => getComputedStyle(element).transitionProperty)).toBe("none");
});

test("keeps intake fields and selected deck after upload failure", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("Recovery Labs");
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "recovery-deck.txt", mimeType: "text/plain", buffer: Buffer.from("Recovery test deck"),
  });
  await page.route("**/api/vc/api/v1/intake/upload**", (route) => route.fulfill({
    status: 503, json: { detail: "Intake service is temporarily unavailable." },
  }));
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Intake service is temporarily unavailable.");
  await expect(dialog.getByLabel("Founder name")).toHaveValue("Avery Founder");
  await expect(dialog.getByLabel("Company name")).toHaveValue("Recovery Labs");
  await expect(dialog.getByText("recovery-deck.txt (0.0 MB)")).toBeVisible();
  await expect(dialog).toBeVisible();
});

test("requires a human alias decision when intake finds a likely name match", async ({ page }) => {
  await openEmptyWorkspace(page);
  const requests: Array<Record<string, unknown>> = [];
  await page.route("**/api/vc/api/v1/intake?*", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    requests.push(body);
    if (requests.length === 1) {
      return route.fulfill({ status: 409, json: { detail: {
        code: "possible_company_matches",
        message: "Some companies have similar names. Review the likely matches before continuing.",
        candidates: [{ company_id: "known-company", name: "Meridian Systems", match_type: "similar_name", similarity: 0.89 }],
      } } });
    }
    return route.fulfill({ status: 202, json: {
      job_id: "alias-intake-job", company_id: "known-company", evaluation_id: "alias-intake-eval",
    } });
  });

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("Meridian System Labs");
  await dialog.getByLabel("Or paste deck text").fill("A short deck summary for identity review.");
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();

  await expect(dialog.getByRole("alert")).toContainText("similar names");
  await expect(dialog.getByText("89% name similarity (suggestion only)")).toBeVisible();
  await expect(dialog.getByText(/Similarity is a clue, not a match decision/)).toBeVisible();
  await expect(dialog.getByLabel("Company name")).toHaveValue("Meridian System Labs");
  await dialog.getByRole("button", { name: "Confirm alias & add version" }).click();

  await expect(dialog).toHaveCount(0);
  expect(requests).toHaveLength(2);
  expect(requests[1]).toMatchObject({
    company_name: "Meridian System Labs",
    intent: "new_deck_version",
    company_id: "known-company",
    confirm_company_alias: true,
    confirmed_distinct_company: false,
  });
});

test("preserves upload and distinct-company choice when the explicit retry fails", async ({ page }) => {
  await openEmptyWorkspace(page);
  const bodies: string[] = [];
  await page.route("**/api/vc/api/v1/intake/upload**", async (route) => {
    const body = route.request().postData() || "";
    bodies.push(body);
    if (bodies.length === 1) {
      return route.fulfill({ status: 409, json: { detail: {
        code: "possible_company_matches",
        message: "Some companies have similar names. Review the likely matches before continuing.",
        candidates: [{ company_id: "possible-company", name: "Northstar AI", match_type: "similar_name", similarity: 0.76 }],
      } } });
    }
    if (bodies.length === 2) {
      return route.fulfill({ status: 503, json: { detail: "The intake service is temporarily unavailable." } });
    }
    return route.fulfill({ status: 202, json: {
      job_id: "distinct-intake-job", company_id: "distinct-company", evaluation_id: "distinct-intake-eval",
    } });
  });

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Jordan Founder");
  await dialog.getByLabel("Company name").fill("Northstar Applied Intelligence");
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "northstar-notes.txt", mimeType: "text/plain", buffer: Buffer.from("Separate company fixture."),
  });
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(dialog.getByRole("button", { name: "Create as a separate company" })).toBeVisible();
  await dialog.getByRole("button", { name: "Create as a separate company" }).click();

  await expect(dialog.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(dialog.getByRole("button", { name: "Create as a separate company" })).toBeVisible();
  await expect(dialog.getByLabel("Company name")).toHaveValue("Northstar Applied Intelligence");
  await expect(dialog.getByText("northstar-notes.txt (0.0 MB)")).toBeVisible();
  await dialog.getByRole("button", { name: "Create as a separate company" }).click();
  await expect(dialog).toHaveCount(0);

  expect(bodies).toHaveLength(3);
  expect(bodies[2]).toContain('name="confirmed_distinct_company"\r\n\r\ntrue');
  expect(bodies[2]).toContain('name="confirm_company_alias"\r\n\r\nfalse');
  expect(bodies[2]).toContain('name="company_name"\r\n\r\nNorthstar Applied Intelligence');
});

test("lets a deck upload confirm a likely company alias and attach it to the selected record", async ({ page }) => {
  await openEmptyWorkspace(page);
  const bodies: string[] = [];
  await page.route("**/api/vc/api/v1/intake/upload**", async (route) => {
    bodies.push(route.request().postData() || "");
    if (bodies.length === 1) return route.fulfill({ status: 409, json: { detail: {
      code: "possible_company_matches", message: "Some companies have similar names.",
      candidates: [{ company_id: "meridian-canonical", name: "Meridian Systems", match_type: "similar_name", similarity: 0.84 }],
    } } });
    return route.fulfill({ status: 202, json: {
      job_id: "upload-alias-job", company_id: "meridian-canonical", evaluation_id: "upload-alias-eval",
    } });
  });

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Morgan Founder");
  await dialog.getByLabel("Company name").fill("Meridian System Labs");
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "meridian-deck.txt", mimeType: "text/plain", buffer: Buffer.from("Deck evidence for the confirmed alias."),
  });
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(dialog.getByText("84% name similarity (suggestion only)")).toBeVisible();
  await dialog.getByRole("button", { name: "Confirm alias & add version" }).click();
  await expect(dialog).toHaveCount(0);

  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toContain('name="company_name"\r\n\r\nMeridian System Labs');
  expect(bodies[1]).toContain('name="intent"\r\n\r\nnew_deck_version');
  expect(bodies[1]).toContain('name="company_id"\r\n\r\nmeridian-canonical');
  expect(bodies[1]).toContain('name="confirm_company_alias"\r\n\r\ntrue');
  expect(bodies[1]).toContain('name="confirmed_distinct_company"\r\n\r\nfalse');
});

test("recovers from a corrupt PDF without losing intake details", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/intake/upload**", (route) => route.fulfill({
    status: 422,
    json: { detail: "This PDF could not be read. It may be damaged or password protected." },
  }));
  const queuedJob = {
    job_id: "pdf-recovery-job", job_type: "evaluation", status: "queued", current_stage: "thesis_gate",
    failure: null, progress: 0, recovery_actions: ["cancel"],
    stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }],
  };
  await page.route("**/api/vc/api/v1/intake?*", (route) => route.fulfill({
    status: 202, json: { job_id: queuedJob.job_id, company_id: "pdf-recovery-company", evaluation_id: "pdf-recovery-evaluation" },
  }));
  await page.route(`**/api/vc/api/v1/jobs/${queuedJob.job_id}?*`, (route) => route.fulfill({ json: queuedJob }));

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Avery Founder");
  await dialog.getByLabel("Company name").fill("Recovery Labs");
  await dialog.getByLabel("Sector").fill("Climate software");
  const disclosure = dialog.getByRole("checkbox", { name: /I understand this data may be sent/ });
  await disclosure.check();
  await dialog.getByLabel("Upload pitch deck").setInputFiles({
    name: "damaged-deck.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a real PDF"),
  });
  await dialog.getByRole("button", { name: "Save and queue" }).click();

  await expect(dialog.getByRole("alert")).toContainText("This PDF could not be read");
  await expect(dialog.getByLabel("Founder name")).toHaveValue("Avery Founder");
  await expect(dialog.getByLabel("Company name")).toHaveValue("Recovery Labs");
  await expect(dialog.getByLabel("Sector")).toHaveValue("Climate software");
  await expect(disclosure).toBeChecked();
  await expect(dialog.getByText("damaged-deck.pdf (0.0 MB)")).toBeVisible();

  await dialog.getByRole("button", { name: "Remove selected file", exact: true }).click();
  const fallbackText = dialog.getByLabel("Or paste deck text");
  await expect(fallbackText).toBeEnabled();
  await fallbackText.fill("Accessible fallback text for the damaged deck.");
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(".job-banner")).toContainText("Queued: Thesis Gate");
});

test("restores evaluation progress after reload and reconnects after a status outage", async ({ page }) => {
  await openEmptyWorkspace(page);
  const runningJob = {
    job_id: "evaluation-reload-recovery",
    job_type: "evaluation",
    status: "running",
    current_stage: "market_analysis",
    failure: null,
    created_at: "2026-11-16T10:00:00Z",
    started_at: "2026-11-16T10:00:01Z",
    completed_at: null,
    stages: [
      { stage: "thesis_gate", status: "succeeded", failure_code: null },
      { stage: "entity_resolution", status: "succeeded", failure_code: null },
      { stage: "market_analysis", status: "running", failure_code: null },
    ],
    progress: 0.55,
    recovery_actions: ["cancel"],
  };
  const partialJob = {
    ...runningJob,
    status: "partial",
    failure: { code: "source_unavailable", detail: "One source did not respond; completed evidence was preserved." },
    completed_at: "2026-11-16T10:00:05Z",
    stages: [
      { stage: "thesis_gate", status: "succeeded", failure_code: null },
      { stage: "entity_resolution", status: "succeeded", failure_code: null },
      { stage: "market_analysis", status: "partial", failure_code: "source_unavailable" },
    ],
    progress: 1,
    recovery_actions: ["retry"],
  };

  await page.route("**/api/vc/api/v1/intake?*", async (route) => {
    expect(route.request().method()).toBe("POST");
    return route.fulfill({ status: 202, json: { job_id: runningJob.job_id, company_id: "company-reload", evaluation_id: "evaluation-reload" } });
  });
  let restoreJobList = false;
  let restorePartialJob = false;
  let statusPollCount = 0;
  await page.route("**/api/vc/api/v1/jobs?*", (route) => route.fulfill({
    json: { jobs: restoreJobList ? [restorePartialJob ? partialJob : runningJob] : [] },
  }));
  await page.route(`**/api/vc/api/v1/jobs/${runningJob.job_id}?*`, async (route) => {
    statusPollCount += 1;
    if (statusPollCount === 1) return route.fulfill({ json: runningJob });
    if (statusPollCount === 2) return route.fulfill({ status: 503, json: { detail: "Job status service is temporarily unavailable." } });
    return route.fulfill({ json: partialJob });
  });

  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Founder name").fill("Maya Founder");
  await dialog.getByLabel("Company name").fill("Reload Recovery Systems");
  await dialog.getByLabel("Or paste deck text").fill("A synthetic diligence deck for interrupted progress recovery.");
  await dialog.getByRole("checkbox", { name: /I understand this data may be sent/ }).check();
  await dialog.getByRole("button", { name: "Save and queue" }).click();
  await expect(page.locator(".job-banner")).toContainText("Running: Market Analysis");

  restoreJobList = true;
  const statusOutage = page.waitForResponse((response) =>
    response.url().includes(`/api/vc/api/v1/jobs/${runningJob.job_id}?`) && response.status() === 503,
  );
  await page.reload();
  await statusOutage;
  await expect(page.locator(".job-banner")).toContainText("Running: Market Analysis");
  await expect(page.locator(".job-banner .job-error")).toContainText("Job status service is temporarily unavailable.");

  restorePartialJob = true;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.locator(".job-banner")).toContainText("Partial: Market Analysis");
  await expect(page.locator(".job-banner .job-stage-list")).toContainText("Thesis Gate: Succeeded");
  await expect(page.locator(".job-banner .job-stage-list")).toContainText("Entity Resolution: Succeeded");
  await expect(page.getByRole("button", { name: "Retry stages" })).toBeVisible();
  await expect(page.locator(".job-banner .job-error")).toHaveCount(0);
});

test("keeps intake keyboard focus inside the dialog and restores the opener on Escape", async ({ page }) => {
  await openEmptyWorkspace(page);
  const opener = page.getByRole("button", { name: "Add a company" });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Add a company" });
  await expect(dialog.getByLabel("Founder name")).toBeFocused();
  await dialog.getByRole("button", { name: "Save and queue" }).focus();
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "Close intake" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});

test("offers retry when workspace loading fails", async ({ page }) => {
  await page.route("**/api/organizations**", (route) => route.fulfill({
    status: 503, json: { error: "Organization access service unavailable" },
  }));
  await page.goto("/");
  const error = page.getByRole("alert").filter({ hasText: "We can’t reach your workspace" });
  await expect(error).toContainText("Organization access service unavailable");
  await expect(error.getByRole("button", { name: "Sign out" })).toBeVisible();
  let retried = false;
  page.on("request", (request) => { if (request.url().includes("/api/organizations")) retried = true; });
  await error.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => retried).toBe(true);
});

test("offers a public-source retry when paid search has no configured price", async ({ page }) => {
  await openEmptyWorkspace(page);
  const scans: string[][] = [];
  let scanNumber = 0;
  await page.route("**/api/vc/api/v1/scanners/run**", async (route) => {
    const body = route.request().postDataJSON() as { sources: string[] };
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    scans.push(body.sources);
    scanNumber += 1;
    return route.fulfill({ status: 202, json: { job_id: `source-job-${scanNumber}`, replayed: false, status: "queued" } });
  });
  await page.route("**/api/vc/api/v1/jobs/source-job-*?organizationId=org-e2e", async (route) => {
    const jobId = new URL(route.request().url()).pathname.split("/").at(-1)!;
    const isBlocked = jobId === "source-job-1";
    return route.fulfill({ json: {
      job_id: jobId, job_type: "sourcing_preview", status: isBlocked ? "awaiting_review" : "succeeded",
      current_stage: "sources", failure: isBlocked ? { code: "provider_budget_not_configured", detail: "Paid search needs configured spending limits." } : null,
      created_at: new Date().toISOString(), started_at: new Date().toISOString(), completed_at: new Date().toISOString(),
      stages: [{ stage: "sources", status: isBlocked ? "partial" : "succeeded", failure_code: null }], progress: 1,
      recovery_actions: isBlocked ? ["retry"] : [],
    } });
  });
  await page.route("**/api/vc/api/v1/jobs/source-job-*/sourcing-preview?organizationId=org-e2e", async (route) => {
    return route.fulfill({ json: { signals: [], preview_id: `preview-${scanNumber}`, errors: {}, usage: {} } });
  });
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  await page.getByRole("textbox", { name: "Sourcing query" }).fill("climate data infrastructure");
  await page.getByRole("button", { name: "Preview sources" }).click();
  await expect(page.getByRole("button", { name: "Run with GitHub, arXiv, and accelerator sources" })).toBeVisible();
  await page.getByRole("button", { name: "Run with GitHub, arXiv, and accelerator sources" }).click();
  await expect(page.getByText("0 results ready for human review.")).toBeVisible();
  expect(scans).toEqual([
    ["github", "arxiv", "producthunt", "accelerator", "substack", "devpost", "linkedin"],
    ["github", "arxiv", "accelerator"],
  ]);
});

test("keeps successful scan results visible while explaining provider outage and uncertain spend", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/scanners/run**", (route) => route.fulfill({ status: 202, json: { job_id: "source-job-partial", replayed: false, status: "queued" } }));
  await page.route("**/api/vc/api/v1/jobs/source-job-partial?organizationId=org-e2e", (route) => route.fulfill({ json: {
    job_id: "source-job-partial", job_type: "sourcing_preview", status: "awaiting_review", current_stage: "sources",
    failure: { code: "provider_outcome_uncertain", detail: "Review before retrying." }, created_at: new Date().toISOString(),
    started_at: new Date().toISOString(), completed_at: new Date().toISOString(),
    stages: [{ stage: "sources", status: "partial", failure_code: "provider_outcome_uncertain" }], progress: 1, recovery_actions: ["retry"],
  } }));
  await page.route("**/api/vc/api/v1/jobs/source-job-partial/sourcing-preview?organizationId=org-e2e", (route) => route.fulfill({ json: {
    signals: [{ signal_id: "signal-1", source: "github", external_id: "repo-1", title: "Atlas Labs repository", source_url: "https://github.com/example/atlas", query: "Atlas", score: 84, observed_at: "2026-11-15T12:00:00Z", summary: "Public repository activity", status: "raw" }],
    preview_id: "preview-partial", errors: { linkedin: "Indexed search provider unavailable" }, usage: { uncertain_outcome: true },
  } }));
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  await page.getByRole("textbox", { name: "Sourcing query" }).fill("Atlas Labs");
  await page.getByRole("button", { name: "Preview sources" }).click();
  await expect(page.getByText("Atlas Labs repository")).toBeVisible();
  await expect(page.locator(".signal-coverage[role='status']")).toContainText("Partial coverage");
  await expect(page.locator(".signal-uncertain[role='alert']")).toContainText("reserved cost was retained");
});

test("clears private workspace state when membership is revoked during a source scan", async ({ page }) => {
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/scanners/run**", (route) => route.fulfill({
    status: 202, json: { job_id: "source-job-revoked", replayed: false, status: "queued" },
  }));
  await page.route("**/api/vc/api/v1/jobs/source-job-revoked?organizationId=org-e2e", (route) => route.fulfill({
    status: 403, json: { detail: "Organization membership has been revoked." },
  }));

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  await page.getByRole("textbox", { name: "Sourcing query" }).fill("private company signal");
  await page.getByRole("button", { name: "Preview sources" }).click();
  await expect(page.getByRole("heading", { name: "You don’t have access to this workspace" })).toBeVisible({ timeout: 7000 });
  await expect(page.getByText("private company signal")).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Workspace view" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Open my workspaces" })).toBeVisible();
  await expect(page).not.toHaveURL(/organizationId=org-e2e/);
});

test("promotes an accepted signal using a human-confirmed company name", async ({ page }) => {
  const sourceSignal = {
    signal_id: "signal-northstar", source: "github", external_id: "repo-northstar",
    title: "Northstar BioSystems founder announces first prototype", source_url: "https://github.com/example/northstar",
    query: "synthetic biology", score: 91, observed_at: "2026-11-15T12:00:00Z", status: "accepted",
    summary: "The repository describes a prototype for lab automation.", reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  await openEmptyWorkspace(page, [sourceSignal]);
  await page.route("**/api/vc/api/v1/signals/signal-northstar/promote?organizationId=org-e2e", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    const body = route.request().postDataJSON() as Record<string, unknown>;
    expect(body.company_name).toBe("Northstar BioSystems, Inc.");
    expect(body.company_name).not.toBe(sourceSignal.title);
    expect(body.founder_name).toBe("Taylor Researcher");
    expect(body.context).toBe("Source result says there is a prototype; verify customer evidence.");
    expect(body.external_processing_acknowledged).toBe(true);
    return route.fulfill({ status: 202, json: {
      company_id: "company-northstar", evaluation_id: "evaluation-northstar", job_id: "job-northstar", replayed: false,
    } });
  });
  await page.route("**/api/vc/api/v1/jobs/job-northstar?organizationId=org-e2e", (route) => route.fulfill({ json: {
    job_id: "job-northstar", job_type: "evaluation", status: "queued", current_stage: "thesis_gate", failure: null,
    created_at: new Date().toISOString(), started_at: null, completed_at: null,
    stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"],
  } }));
  await page.route("**/api/vc/api/v1/companies/company-northstar?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company: { company_id: "company-northstar", name: "Northstar BioSystems, Inc.", website_url: null, sector: null,
      stage: null, pipeline_stage: null, geography: null, updated_at: new Date().toISOString(), profile: {}, version: 1 },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const signalRow = page.locator(".watchlist-row").filter({ hasText: sourceSignal.title });
  await expect(signalRow.getByRole("button", { name: "Promote to diligence" })).toBeVisible();
  await signalRow.getByRole("button", { name: "Promote to diligence" }).click();
  const dialog = page.getByRole("dialog", { name: "Promote signal to diligence" });
  await expect(dialog.getByLabel("Canonical company name")).toHaveValue("");
  await expect(dialog.getByText(sourceSignal.title)).toBeVisible();
  await expect(dialog.getByText("The repository describes a prototype for lab automation.")).toBeVisible();
  await dialog.getByLabel("Canonical company name").fill("Northstar BioSystems, Inc.");
  await dialog.getByLabel("Founder name (optional)").fill("Taylor Researcher");
  await dialog.getByLabel("Research context (optional)").fill("Source result says there is a prototype; verify customer evidence.");
  await dialog.getByRole("checkbox", { name: /I understand these details may be sent/ }).check();
  await dialog.getByRole("button", { name: "Create diligence record" }).click();

  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Northstar BioSystems, Inc." })).toBeVisible();
  await expect(page.locator(".job-banner")).toContainText("Queued");
  await expect(page).toHaveURL(/company=company-northstar/);
});

test("recovers from a duplicate promotion by explicitly attaching the signal to an existing company", async ({ page }) => {
  const signal = {
    signal_id: "signal-duplicate", source: "github", external_id: "repo-duplicate", title: "Meridian Bio publishes a prototype",
    source_url: "https://github.com/example/meridian", query: "biotech", score: 89,
    observed_at: "2026-11-15T12:00:00Z", status: "accepted", summary: "A public repository describes a prototype.",
    reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  await openEmptyWorkspace(page, [signal]);
  let promotionCount = 0;
  const postedBodies: Array<Record<string, unknown>> = [];
  await page.route("**/api/vc/api/v1/signals/signal-duplicate/promote?organizationId=org-e2e", async (route) => {
    expect(route.request().method()).toBe("POST");
    postedBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    promotionCount += 1;
    if (promotionCount === 1) return route.fulfill({ status: 409, json: { detail: {
      code: "duplicate_company", message: "A matching company record already exists.",
      candidates: [{ company_id: "company-meridian", name: "Meridian Bio, Inc." }],
    } } });
    expect(postedBodies[1]).toMatchObject({
      company_name: "Meridian Bio, Inc.", founder_name: "Riya Shah",
      context: "Verify whether the prototype has paying customers.", external_processing_acknowledged: true,
      existing_company_id: "company-meridian",
    });
    return route.fulfill({ status: 202, json: {
      company_id: "company-meridian", evaluation_id: "evaluation-meridian", job_id: "job-meridian", replayed: false,
    } });
  });
  await page.route("**/api/vc/api/v1/jobs/job-meridian?organizationId=org-e2e", (route) => route.fulfill({ json: {
    job_id: "job-meridian", job_type: "evaluation", status: "queued", current_stage: "thesis_gate", failure: null,
    created_at: new Date().toISOString(), started_at: null, completed_at: null,
    stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"],
  } }));
  await page.route("**/api/vc/api/v1/companies/company-meridian?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company: { company_id: "company-meridian", name: "Meridian Bio, Inc.", website_url: null, sector: "Biotech", stage: "Seed", pipeline_stage: "Diligence", geography: "Pune", updated_at: new Date().toISOString(), profile: {}, version: 1 },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const row = page.locator(".watchlist-row").filter({ hasText: signal.title });
  await row.getByRole("button", { name: "Promote to diligence" }).click();
  const dialog = page.getByRole("dialog", { name: "Promote signal to diligence" });
  await dialog.getByLabel("Canonical company name").fill("Meridian Bio, Inc.");
  await dialog.getByLabel("Founder name (optional)").fill("Riya Shah");
  await dialog.getByLabel("Research context (optional)").fill("Verify whether the prototype has paying customers.");
  await dialog.getByRole("checkbox", { name: /I understand these details may be sent/ }).check();
  await dialog.getByRole("button", { name: "Create diligence record" }).click();

  await expect(dialog.getByRole("alert")).toContainText("A matching company record already exists.");
  await expect(dialog.getByLabel("Canonical company name")).toHaveValue("Meridian Bio, Inc.");
  await expect(dialog.getByLabel("Founder name (optional)")).toHaveValue("Riya Shah");
  await expect(dialog.getByLabel("Research context (optional)")).toHaveValue("Verify whether the prototype has paying customers.");
  await expect(dialog.getByRole("checkbox", { name: /I understand these details may be sent/ })).toBeChecked();
  await dialog.getByRole("button", { name: "Attach to Meridian Bio, Inc." }).click();

  await expect(page.getByRole("heading", { name: "Meridian Bio, Inc." })).toBeVisible();
  await expect(page.locator(".job-banner")).toContainText("Queued");
  await expect(page).toHaveURL(/company=company-meridian/);
  expect(promotionCount).toBe(2);
  expect(postedBodies[0]).not.toHaveProperty("existing_company_id");
});

test("shows likely company matches during signal promotion and honors a distinct-company choice", async ({ page }) => {
  const signal = {
    signal_id: "signal-similar-name", source: "github", external_id: "repo-similar-name",
    title: "Northstar announces a research prototype", source_url: "https://github.com/example/northstar",
    query: "robotics", score: 86, observed_at: "2026-11-15T12:00:00Z", status: "accepted",
    summary: "A public repository describes an early prototype.", reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  await openEmptyWorkspace(page, [signal]);
  const postedBodies: Array<Record<string, unknown>> = [];
  await page.route("**/api/vc/api/v1/signals/signal-similar-name/promote?organizationId=org-e2e", async (route) => {
    postedBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    if (postedBodies.length === 1) return route.fulfill({ status: 409, json: { detail: {
      code: "possible_company_matches", message: "Some companies have similar names.",
      candidates: [{ company_id: "northstar-existing", name: "Northstar Robotics", match_type: "similar_name", similarity: 0.78 }],
    } } });
    return route.fulfill({ status: 202, json: {
      company_id: "northstar-distinct", evaluation_id: "northstar-distinct-eval", job_id: "northstar-distinct-job",
    } });
  });
  await page.route("**/api/vc/api/v1/jobs/northstar-distinct-job?organizationId=org-e2e", (route) => route.fulfill({ json: {
    job_id: "northstar-distinct-job", job_type: "evaluation", status: "queued", current_stage: "thesis_gate", failure: null,
    created_at: new Date().toISOString(), started_at: null, completed_at: null,
    stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"],
  } }));
  await page.route("**/api/vc/api/v1/companies/northstar-distinct?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company: { company_id: "northstar-distinct", name: "Northstar Applied Systems", website_url: null, sector: null,
      stage: null, pipeline_stage: null, geography: null, updated_at: new Date().toISOString(), profile: {}, version: 1 },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const row = page.locator(".watchlist-row").filter({ hasText: signal.title });
  await row.getByRole("button", { name: "Promote to diligence" }).click();
  const dialog = page.getByRole("dialog", { name: "Promote signal to diligence" });
  await dialog.getByLabel("Canonical company name").fill("Northstar Applied Systems");
  await dialog.getByRole("checkbox", { name: /I understand these details may be sent/ }).check();
  await dialog.getByRole("button", { name: "Create diligence record" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Some companies have similar names");
  await expect(dialog.getByText("78% name similarity (suggestion only)")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Create as a separate company" })).toBeVisible();
  await dialog.getByRole("button", { name: "Create as a separate company" }).click();

  await expect(dialog).toHaveCount(0);
  expect(postedBodies).toHaveLength(2);
  expect(postedBodies[1]).toMatchObject({
    company_name: "Northstar Applied Systems",
    confirmed_distinct_company: true,
  });
  expect(postedBodies[1]).not.toHaveProperty("existing_company_id");
});

test("takes a reviewed signal through diligence and an IC record, then limits viewer controls", async ({ page }) => {
  const signal = {
    signal_id: "signal-fund-flow", source: "github", external_id: "repo-fund-flow",
    title: "Meridian Bio publishes a lab automation prototype", source_url: "https://github.com/example/meridian",
    query: "lab automation", score: 88, observed_at: "2026-11-15T12:00:00Z", status: "accepted",
    summary: "A public repository describes an early lab automation prototype.",
    reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  let role = "member";
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [], next_cursor: null } });
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [signal] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T00:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const row = page.locator(".watchlist-row").filter({ hasText: signal.title });
  await row.getByRole("button", { name: "Promote to diligence" }).click();
  const promotion = page.getByRole("dialog", { name: "Promote signal to diligence" });
  await promotion.getByLabel("Canonical company name").fill("Meridian Bio, Inc.");
  await promotion.getByLabel("Founder name (optional)").fill("Riya Shah");
  await promotion.getByRole("checkbox", { name: /I understand these details may be sent/ }).check();
  await page.route("**/api/vc/api/v1/signals/signal-fund-flow/promote?organizationId=org-e2e", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toMatchObject({ company_name: "Meridian Bio, Inc.", founder_name: "Riya Shah", external_processing_acknowledged: true });
    return route.fulfill({ status: 202, json: { company_id: "company-meridian", evaluation_id: "evaluation-meridian", job_id: "job-meridian", replayed: false } });
  });
  await page.route("**/api/vc/api/v1/jobs/job-meridian?organizationId=org-e2e", (route) => route.fulfill({ json: {
    job_id: "job-meridian", job_type: "evaluation", status: "succeeded", current_stage: "complete", failure: null,
    created_at: "2026-11-16T00:00:00Z", started_at: "2026-11-16T00:00:01Z", completed_at: "2026-11-16T00:00:30Z",
    stages: [{ stage: "thesis_gate", status: "succeeded", failure_code: null }, { stage: "complete", status: "succeeded", failure_code: null }], progress: 1, recovery_actions: [],
  } }));
  const dossier = {
    company: { company_id: "company-meridian", name: "Meridian Bio, Inc.", website_url: null, sector: "Biotech", stage: "Seed", pipeline_stage: "Diligence", geography: "Pune", updated_at: "2026-11-16T00:00:00Z", profile: {}, version: 1 },
    evaluations: [{ evaluation_id: "evaluation-meridian", run_number: 1, status: "succeeded", result: { memo: { thesis: "Lab automation may improve research throughput; customer adoption remains unverified." } }, created_at: "2026-11-16T00:00:00Z", completed_at: "2026-11-16T00:00:30Z", evidence: [], claims: [], artifacts: [] }], notes: [], decisions: [], tasks: [], ratings: [],
  };
  let recordedDecisions: Array<Record<string, unknown>> = [];
  await page.route("**/api/vc/api/v1/companies/company-meridian?organizationId=org-e2e", (route) => route.fulfill({ json: { ...dossier, decisions: recordedDecisions } }));
  await page.route("**/api/vc/api/v1/companies/company-meridian/decisions?organizationId=org-e2e", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    expect(route.request().postDataJSON()).toMatchObject({ outcome: "pass", rationale: "Prototype is clear; no validated customer adoption yet.", evaluation_id: "evaluation-meridian" });
    const decision = {
      decision_id: "decision-meridian", outcome: "pass", rationale: "Prototype is clear; no validated customer adoption yet.",
      decided_by: "user:member-1", decided_at: "2026-11-16T00:05:00Z", evaluation_id: "evaluation-meridian",
    };
    recordedDecisions = [decision];
    return route.fulfill({ status: 201, json: { decision } });
  });
  await page.route("**/api/vc/api/v1/companies/company-meridian/evaluations/evaluation-meridian/export?**", async (route) => {
    expect(new URL(route.request().url()).searchParams.get("format")).toBe("markdown");
    return route.fulfill({ status: 200, contentType: "text/markdown", headers: { "content-disposition": 'attachment; filename="meridian-ic-package.md"' }, body: "# Meridian Bio, Inc.\n\n## IC decision\nPass" });
  });
  await promotion.getByRole("button", { name: "Create diligence record" }).click();
  await expect(page.getByRole("heading", { name: "Meridian Bio, Inc." })).toBeVisible();
  await expect(page.locator(".job-banner")).toContainText("Queued");
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const icPanel = page.getByRole("region", { name: "Investment committee record" });
  await icPanel.getByLabel("Decision").selectOption("pass");
  await icPanel.getByLabel("Partner rationale").fill("Prototype is clear; no validated customer adoption yet.");
  await icPanel.getByRole("button", { name: "Record IC decision" }).click();
  await expect(icPanel).toContainText("Prototype is clear; no validated customer adoption yet.");
  await expect(icPanel).toContainText("member-1");
  await expect(icPanel).toContainText("Evaluation evaluati");
  await page.getByRole("tab", { name: "Evaluations" }).click();
  const packageDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Markdown" }).click();
  const downloadedPackage = await packageDownload;
  expect(downloadedPackage.suggestedFilename()).toBe("meridian-ic-package.md");
  await expect(page.getByRole("status").filter({ hasText: "Markdown package downloaded" })).toBeVisible();

  role = "viewer";
  await page.reload();
  await page.goto("/?organizationId=org-e2e&company=company-meridian");
  await expect(page.getByRole("heading", { name: "Meridian Bio, Inc." })).toBeVisible();
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  const viewerPanel = page.getByRole("region", { name: "Investment committee record" });
  await expect(viewerPanel).toContainText("Prototype is clear; no validated customer adoption yet.");
  await expect(viewerPanel.getByRole("button", { name: "Record IC decision" })).toHaveCount(0);
  await expect(viewerPanel.getByLabel("Partner rationale")).toHaveCount(0);
});

test("preserves signal promotion fields when the API fails", async ({ page }) => {
  const signal = {
    signal_id: "signal-recovery", source: "github", external_id: "repo-recovery", title: "Recovery startup prototype",
    source_url: "https://github.com/example/recovery", query: "recovery", score: 80,
    observed_at: "2026-11-15T12:00:00Z", status: "accepted", summary: "A repository mentions a prototype.",
    reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  await openEmptyWorkspace(page, [signal]);
  await page.route("**/api/vc/api/v1/signals/signal-recovery/promote?organizationId=org-e2e", (route) => route.fulfill({
    status: 503, json: { detail: "Diligence service is temporarily unavailable." },
  }));
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const row = page.locator(".watchlist-row").filter({ hasText: signal.title });
  await row.getByRole("button", { name: "Promote to diligence" }).click();
  const dialog = page.getByRole("dialog", { name: "Promote signal to diligence" });
  await dialog.getByLabel("Canonical company name").fill("Recovery Systems");
  await dialog.getByRole("checkbox", { name: /I understand these details may be sent/ }).check();
  await dialog.getByRole("button", { name: "Create diligence record" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Diligence service is temporarily unavailable.");
  await expect(dialog.getByLabel("Canonical company name")).toHaveValue("Recovery Systems");
  await expect(dialog).toBeVisible();
});

test("restores the selected dossier with browser Back and Forward", async ({ page }) => {
  const companies = [
    { company_id: "company-alpha", name: "Alpha Robotics", updated_at: "2026-11-15T12:00:00Z", version: 1 },
    { company_id: "company-beta", name: "Beta Materials", updated_at: "2026-11-15T12:00:00Z", version: 1 },
  ];
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/companies/search**", (route) => route.fulfill({ json: { results: companies, next_cursor: null } }));
  await page.route("**/api/vc/api/v1/companies/company-alpha**", (route) => route.fulfill({ json: {
    company: { ...companies[0], website_url: null, sector: null, stage: null, pipeline_stage: null, geography: null, profile: {} },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.route("**/api/vc/api/v1/companies/company-beta**", (route) => route.fulfill({ json: {
    company: { ...companies[1], website_url: null, sector: null, stage: null, pipeline_stage: null, geography: null, profile: {} },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.reload();

  await page.getByRole("button", { name: /Alpha Robotics/ }).click();
  await expect(page.getByRole("heading", { name: "Alpha Robotics" })).toBeVisible();
  await page.getByRole("button", { name: /Beta Materials/ }).click();
  await expect(page.getByRole("heading", { name: "Beta Materials" })).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/company=company-alpha/);
  await expect(page.getByRole("heading", { name: "Alpha Robotics" })).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(/company=company-beta/);
  await expect(page.getByRole("heading", { name: "Beta Materials" })).toBeVisible();
});

test("syncs claim pages with the original PDF and preserves a new-tab recovery path", async ({ page }) => {
  const company = { company_id: "company-deck", name: "Deck Evidence Co", updated_at: "2026-11-16T12:00:00Z", version: 1 };
  let signedLinkRequests = 0;
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/companies/search**", (route) => route.fulfill({ json: { results: [company], next_cursor: null } }));
  await page.route("**/api/vc/api/v1/companies/company-deck**", (route) => route.fulfill({ json: {
    company: { ...company, website_url: null, sector: "Climate", stage: "Seed", pipeline_stage: "Diligence", geography: "Berlin", profile: {} },
    evaluations: [{ evaluation_id: "eval-deck", run_number: 1, status: "succeeded", result: { raw_inputs: { visual_analysis: {
      status: "succeeded", artifact_id: "artifact-deck", notice: "Model-assisted deck observation; not independent evidence.",
      observations: [{ artifact_id: "artifact-deck", page_number: 3, observation: "Revenue chart trends upward; units are not legible.", verification_status: "unverified" }],
    } } }, created_at: "2026-11-16T12:00:00Z", completed_at: null, evidence: [],
      claims: [{ claim_id: "claim-deck", claim_text: "The pilot reached 40 customers.", source_kind: "deck", status: "unverified", model_confidence: 0.7, source_artifact_id: "artifact-deck", source_page_number: 2, evidence_references: [{ evidence_id: "evidence-deck", supporting_excerpt: "40 pilot customers" }] }],
      artifacts: [{ artifact_id: "artifact-deck", artifact_type: "deck", filename: "deck.pdf", content_type: "application/pdf", byte_size: 2048, sha256: "hash", page_count: 3 }] }],
    notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.route("**/api/vc/api/v1/artifacts/artifact-deck/pages?*", (route) => route.fulfill({ json: { pages: [
    { page_number: 1, text: "Company overview", extraction_method: "text" },
    { page_number: 2, text: "40 pilot customers", extraction_method: "ocr" },
    { page_number: 3, text: "Financial outlook", extraction_method: "text" },
  ] } }));
  await page.route("**/api/vc/api/v1/artifacts/artifact-deck/download?*", (route) => {
    signedLinkRequests += 1;
    if (signedLinkRequests === 1 || signedLinkRequests === 3) return route.fulfill({ status: 503, json: { detail: "Secure link service unavailable." } });
    return route.fulfill({ json: { download_url: "https://private.example/deck.pdf?signature=short-lived" } });
  });

  await page.reload();
  await page.getByRole("textbox", { name: "Search company names" }).fill("deck");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Deck Evidence Co/ }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await page.getByRole("button", { name: "Open deck page 2" }).click();
  const review = page.getByRole("region", { name: "Deck evidence for deck.pdf" });
  await expect(review.getByRole("button", { name: "Page 2 · OCR" })).toHaveAttribute("aria-current", "page");
  await expect(review.getByText("OCR text, verify against original")).toBeVisible();
  await expect(review.locator("iframe")).toHaveCount(0);
  const visuals = page.locator(".visual-observations");
  await expect(visuals.getByText("Model-assisted deck observation; not independent evidence.")).toBeVisible();
  await expect(visuals.getByText("Revenue chart trends upward; units are not legible.")).toBeVisible();
  await visuals.getByRole("button", { name: "Open deck page 3" }).click();
  await expect(review.getByRole("button", { name: "Page 3", exact: true })).toHaveAttribute("aria-current", "page");
  await review.getByRole("button", { name: "Page 2 · OCR" }).click();
  expect(signedLinkRequests).toBe(0);

  await review.getByRole("button", { name: "Load original page 2" }).click();
  await expect(review.getByRole("alert")).toContainText("Secure link service unavailable.");
  await review.getByRole("button", { name: "Retry secure link" }).click();
  const preview = review.getByTitle("Original PDF, page 2");
  await expect(preview).toHaveAttribute("src", /#page=2$/);
  await expect(review.getByRole("link", { name: "Open in new tab" })).toHaveAttribute("href", /#page=2$/);
  await expect(review.getByRole("link", { name: "Open page 2 in new tab" })).toHaveAttribute("href", /#page=2$/);

  await review.getByRole("button", { name: "Page 3" }).click();
  await expect(review.getByTitle("Original PDF, page 3")).toHaveAttribute("src", /#page=3$/);
  await expect(review.getByRole("link", { name: "Open in new tab" })).toHaveAttribute("href", /#page=3$/);
  await review.getByRole("button", { name: "Refresh secure link" }).click();
  await expect(review.getByRole("alert")).toContainText("Secure link service unavailable.");
  await expect(review.getByTitle("Original PDF, page 3")).toHaveAttribute("src", /#page=3$/);
  expect(signedLinkRequests).toBe(3);
});

test("creates a cited follow-up task for an unverifiable claim and retains the draft after failure", async ({ page }) => {
  const company = { company_id: "company-claim-task", name: "Claim Review Co", updated_at: "2026-11-16T12:00:00Z", version: 1 };
  let role = "member";
  let failures = 1;
  const dossier = { company: { ...company, website_url: null, sector: "Climate", stage: "Seed", pipeline_stage: "Diligence", geography: "Berlin", profile: {} },
    evaluations: [{ evaluation_id: "eval-claim", run_number: 1, status: "succeeded", result: {}, created_at: "2026-11-16T12:00:00Z", completed_at: null, evidence: [],
      claims: [{ claim_id: "claim-1", claim_text: "The pilot reached 40 customers.", source_kind: "deck", status: "unverifiable", model_confidence: 0.4, source_artifact_id: "artifact-1", source_page_number: 2, evidence_references: [{ evidence_id: "evidence-1", supporting_excerpt: "40 pilot customers" }] }],
      artifacts: [{ artifact_id: "artifact-1", artifact_type: "deck", filename: "pilot.pdf", content_type: "application/pdf", byte_size: 100, sha256: "hash", page_count: 2 }] }], notes: [], decisions: [], tasks: [], ratings: [] };
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [company], next_cursor: null } });
    if (path.endsWith("/companies/company-claim-task")) return route.fulfill({ json: dossier });
    if (path.endsWith("/companies/company-claim-task/tasks") && request.method() === "POST") {
      expect(request.headers()["idempotency-key"]).toBeTruthy();
      expect(request.postDataJSON()).toMatchObject({ title: "Review claim: The pilot reached 40 customers.", description: expect.stringContaining("40 pilot customers") });
      expect(request.postDataJSON().description).toContain("pilot.pdf, page 2");
      if (failures-- > 0) return route.fulfill({ status: 503, json: { detail: "Task service unavailable." } });
      return route.fulfill({ status: 201, json: { task: { task_id: "task-claim", title: "Review claim: The pilot reached 40 customers.", description: request.postDataJSON().description, status: "open", version: 1 } } });
    }
    if (path.endsWith("/jobs")) return route.fulfill({ json: { jobs: [] } });
    if (path.endsWith("/watchlists")) return route.fulfill({ json: { watchlists: [] } });
    if (path.endsWith("/signals")) return route.fulfill({ json: { signals: [] } });
    if (path.endsWith("/saved-searches")) return route.fulfill({ json: { saved_searches: [] } });
    if (path.endsWith("/members")) return route.fulfill({ json: { members: [] } });
    if (path.endsWith("/notifications")) return route.fulfill({ json: { notifications: [] } });
    if (path.endsWith("/integrations/slack")) return route.fulfill({ json: { configured: false } });
    if (path.endsWith("/budgets")) return route.fulfill({ json: { daily_limit_usd: 0, monthly_limit_usd: 0, storage_limit_bytes: 0, spending_enabled: false } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: new Date().toISOString(), queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await page.getByRole("textbox", { name: "Search company names" }).fill("claim");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Claim Review Co/ }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  const action = page.getByRole("button", { name: "Create diligence follow-up" });
  await expect(action).toBeVisible();
  await action.click();
  await expect(page.locator(".claim-card [role=alert]")).toContainText("Task service unavailable.");
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  await expect(page.getByLabel("Task title")).toHaveValue("Review claim: The pilot reached 40 customers.");
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await page.getByRole("button", { name: "Create diligence follow-up" }).click();
  await page.getByRole("tab", { name: "Notes and decisions" }).click();
  await expect(page.locator(".company-task-panel")).toContainText("Review claim: The pilot reached 40 customers.");
  role = "viewer";
  await page.reload();
  await page.getByRole("textbox", { name: "Search company names" }).fill("claim");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Claim Review Co/ }).click();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await expect(page.getByText("The pilot reached 40 customers.", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Create diligence follow-up" })).toHaveCount(0);
});

test("keeps the first research action usable on a narrow mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openEmptyWorkspace(page);
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  await expect(page.getByRole("textbox", { name: "Sourcing query" })).toBeVisible();
  const noHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  expect(noHorizontalOverflow).toBe(true);

  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Companies" }).click();
  await page.getByRole("button", { name: "Add a company" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a company" });
  await expect(dialog.getByLabel("Company name")).toBeVisible();
  const dialogBounds = await dialog.boundingBox();
  expect(dialogBounds).not.toBeNull();
  expect(dialogBounds!.x).toBeGreaterThanOrEqual(0);
  expect(dialogBounds!.x + dialogBounds!.width).toBeLessThanOrEqual(390);
});

test("reflows the administrator workspace chrome at 200 and 400 percent zoom viewports", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 900 });
  await openEmptyWorkspace(page);
  const sidebar = page.locator(".workspace-sidebar");
  await expect(sidebar).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  for (const viewport of [{ width: 640, height: 900 }, { width: 320, height: 800 }]) {
    await page.setViewportSize(viewport);
    await expect(sidebar).toBeVisible();
    // Every control in the chrome stays inside the viewport, so nothing needs sideways scrolling to reach.
    const measurements = await sidebar.evaluate((element) => ({
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: window.innerWidth,
      controls: [...element.querySelectorAll<HTMLElement>("button, a, summary, select")]
        .map((control) => control.getBoundingClientRect())
        .filter((bounds) => bounds.width > 0)
        .map((bounds) => ({ left: bounds.left, right: bounds.right })),
    }));
    expect(measurements.documentWidth).toBeLessThanOrEqual(measurements.viewportWidth);
    expect(measurements.controls.length).toBeGreaterThanOrEqual(5);
    for (const control of measurements.controls) {
      expect(control.left).toBeGreaterThanOrEqual(0);
      expect(control.right).toBeLessThanOrEqual(measurements.viewportWidth);
    }
    await openSettings(page, "Export and delete");
    await expect(page.locator(".product-organization-export")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
});

test("keeps unusually long company names readable without horizontal scrolling on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await openEmptyWorkspace(page);
  const companyName = "Neurovascular" + "Biotechnology".repeat(12);
  await page.route("**/api/vc/api/v1/companies/company-long-name?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company: { company_id: "company-long-name", name: companyName, website_url: null, sector: "Biotechnology", stage: null, pipeline_stage: null, geography: null, updated_at: "2026-11-16T12:00:00Z", profile: {}, version: 1 },
    evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.goto("/?organizationId=org-e2e&company=company-long-name");
  const heading = page.getByRole("heading", { name: companyName });
  await expect(heading).toBeVisible();
  await expect.poll(() => heading.evaluate((element) => element.getBoundingClientRect().height)).toBeGreaterThan(30);
  const measurements = await heading.evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  expect(measurements.scrollWidth).toBeLessThanOrEqual(measurements.clientWidth);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("shows tenant operations usage beside admin spend and storage controls", async ({ page }) => {
  await openEmptyWorkspace(page);
  await openSettings(page, "Budget and storage");
  const budget = page.locator(".product-budget");
  const overview = budget.getByRole("region", { name: "Operations overview" });
  await expect(overview).toBeVisible();
  await expect(overview.getByText("2 queued")).toBeVisible();
  await expect(overview.getByText("$4.25 settled")).toBeVisible();
  await expect(overview.getByText("$0.80 reserved, 1 provider decision awaiting review")).toBeVisible();
  await expect(overview.getByText("1.0 MB of 4.0 MB")).toBeVisible();
  await expect(overview.getByText("256 KB reserved")).toBeVisible();
  await expect(overview.getByText("3 failed in 7 days")).toBeVisible();
});

test("recovers a failed Slack notification after the retry endpoint briefly fails", async ({ page }) => {
  await openEmptyWorkspace(page);
  let retryAttempts = 0;
  await page.route("**/api/vc/api/v1/integrations/slack?organizationId=org-e2e", (route) => route.fulfill({ json: { configured: true } }));
  await page.route("**/api/vc/api/v1/notifications?organizationId=org-e2e", (route) => route.fulfill({ json: { notifications: retryAttempts >= 2 ? [{
    notification_id: "notification-recovery", event_type: "evaluation_completed", status: "queued", attempts: 1,
    failure_code: null, created_at: "2026-11-16T12:00:00Z", delivered_at: null,
  }] : [{
    notification_id: "notification-recovery", event_type: "evaluation_completed", status: "failed", attempts: 2,
    failure_code: "slack_timeout", created_at: "2026-11-16T12:00:00Z", delivered_at: null,
  }] } }));
  await page.route("**/api/vc/api/v1/notifications/notification-recovery/retry?organizationId=org-e2e", async (route) => {
    expect(route.request().method()).toBe("POST");
    retryAttempts += 1;
    if (retryAttempts === 1) return route.fulfill({ status: 503, json: { detail: "Notification service temporarily unavailable." } });
    return route.fulfill({ status: 202, json: { notification_id: "notification-recovery", status: "queued" } });
  });
  await page.reload();

  await openSettings(page, "Slack alerts");
  const alerts = page.locator(".product-slack");
  await expect(alerts.getByText("slack timeout, 2 attempts")).toBeVisible();
  await alerts.getByRole("button", { name: "Retry" }).click();
  await expect(alerts.getByRole("status")).toContainText("Notification service temporarily unavailable.");
  await expect(alerts.getByText("slack timeout, 2 attempts")).toBeVisible();
  await alerts.getByRole("button", { name: "Retry" }).click();
  await expect(alerts.getByText("Notification queued for retry.", { exact: true })).toBeVisible();
  await expect(alerts.getByText("1 notification queued or delivering.")).toBeVisible();
  await expect(alerts.getByRole("button", { name: "Retry" })).toHaveCount(0);
  expect(retryAttempts).toBe(2);
});

test("keeps a successful Slack retry distinct from a failed status refresh", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await openEmptyWorkspace(page);
  let retryAccepted = false;
  let failNextStatusRead = false;
  await page.route("**/api/vc/api/v1/integrations/slack?organizationId=org-e2e", (route) => route.fulfill({ json: { configured: true } }));
  await page.route("**/api/vc/api/v1/notifications?organizationId=org-e2e", (route) => {
    if (failNextStatusRead) {
      failNextStatusRead = false;
      return route.fulfill({ status: 503, json: { detail: "Delivery status temporarily unavailable." } });
    }
    return route.fulfill({ json: { notifications: retryAccepted ? [{
      notification_id: "notification-refresh", event_type: "evaluation_completed", status: "queued", attempts: 3,
      failure_code: null, created_at: "2026-11-16T12:00:00Z", delivered_at: null,
    }] : [{
      notification_id: "notification-refresh", event_type: "evaluation_completed", status: "failed", attempts: 2,
      failure_code: "slack_timeout", created_at: "2026-11-16T12:00:00Z", delivered_at: null,
    }] } });
  });
  await page.route("**/api/vc/api/v1/notifications/notification-refresh/retry?organizationId=org-e2e", (route) => {
    retryAccepted = true;
    failNextStatusRead = true;
    return route.fulfill({ status: 202, json: { notification_id: "notification-refresh", status: "queued" } });
  });
  await page.reload();

  await openSettings(page, "Slack alerts");
  const alerts = page.locator(".product-slack");
  await alerts.getByRole("button", { name: "Retry" }).click();
  await expect(alerts.locator('[role="status"]').filter({ hasText: "Notification queued for retry." })).toContainText("Delivery status could not be refreshed.");
  await expect(alerts.getByRole("button", { name: "Refresh status" })).toBeVisible();
  await expect(alerts.getByText("1 notification queued or delivering.")).toBeVisible();

  await alerts.getByRole("button", { name: "Refresh status" }).click();
  await expect(alerts.locator('[role="status"]').filter({ hasText: "Delivery status refreshed." })).toHaveText("Delivery status refreshed.");
  await expect(alerts.getByRole("button", { name: "Retry" })).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test("recovers the operations overview after a temporary metrics outage", async ({ page }) => {
  await openEmptyWorkspace(page);
  await openSettings(page, "Budget and storage");
  const budget = page.locator(".product-budget");
  let attempt = 0;
  await page.route("**/api/vc/api/v1/operations/overview**", async (route) => {
    attempt += 1;
    if (attempt === 1) return route.fulfill({ status: 503, json: { detail: "Usage service temporarily unavailable." } });
    return route.fulfill({ json: {
      generated_at: "2026-11-15T12:00:00Z",
      queue: { queued: 0, running: 0, awaiting_review: 0, failed_last_7d: 0, oldest_queued_seconds: 0 },
      provider_usage_30d: { settled_usd: 0 },
      provider_usage_outstanding: { reserved_usd: 0 },
      provider_reviews_pending: 0,
      storage: { used_bytes: 0, reserved_bytes: 0, limit_bytes: 0 },
    } });
  });
  const overview = budget.getByRole("region", { name: "Operations overview" });
  await overview.getByRole("button", { name: "Refresh usage" }).click();
  await expect(overview.getByRole("alert")).toContainText("Usage service temporarily unavailable.");
  await overview.getByRole("button", { name: "Retry" }).click();
  await expect(overview.getByText("0 queued, 0 running")).toBeVisible();
});

test("keeps keyboard focus inside signal promotion and restores its trigger on Escape", async ({ page }) => {
  const signal = {
    signal_id: "signal-keyboard", source: "github", external_id: "repo-keyboard", title: "Keyboard Startup prototype",
    source_url: "https://github.com/example/keyboard", query: "keyboard", score: 80,
    observed_at: "2026-11-15T12:00:00Z", status: "accepted", summary: "A repository describes an early prototype.",
    reviewed_by: "user:partner-1", reviewed_at: "2026-11-15T13:00:00Z",
  };
  await openEmptyWorkspace(page, [signal]);
  await page.getByRole("navigation", { name: "Workspace view" }).getByRole("button", { name: "Sourcing" }).click();
  const trigger = page.locator(".watchlist-row").filter({ hasText: signal.title }).getByRole("button", { name: "Promote to diligence" });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Promote signal to diligence" });
  const companyName = dialog.getByLabel("Canonical company name");
  const first = dialog.getByRole("button", { name: "Close promotion" });
  const submit = dialog.getByRole("button", { name: "Create diligence record" });
  await expect(companyName).toBeFocused();

  await first.focus();
  await first.press("Shift+Tab");
  await expect(submit).toBeFocused();
  await submit.press("Tab");
  await expect(first).toBeFocused();
  await companyName.press("Escape");

  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("switches between synchronized company list and sector-stage discovery map", async ({ page }) => {
  const companies = [
    { company_id: "company-northstar", name: "Northstar Bio", website_url: null, sector: "Climate", stage: "Series A", pipeline_stage: "diligence", geography: "Berlin", updated_at: "2026-11-15T12:00:00Z" },
    { company_id: "company-fern", name: "Fern Robotics", website_url: null, sector: "Climate", stage: "Seed", pipeline_stage: "sourcing", geography: "Pune", updated_at: "2026-11-14T12:00:00Z" },
    { company_id: "company-orbit", name: "Orbit Ledger", website_url: null, sector: "Fintech", stage: "Unknown", pipeline_stage: "review", geography: "London", updated_at: "2026-11-13T12:00:00Z" },
  ];
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/companies/search**", (route) => route.fulfill({ json: { results: companies, next_cursor: null } }));
  await page.route("**/api/vc/api/v1/companies/company-northstar?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company: companies[0], evaluations: [], notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.reload();
  await page.getByRole("textbox", { name: "Search company names" }).fill("startup");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  const list = page.getByRole("region", { name: "Company search results" });
  await expect(list).toContainText("Northstar Bio");
  await expect(list).toContainText("Fern Robotics");

  await list.getByRole("button", { name: "By stage" }).click();
  const map = list.getByRole("region", { name: "Company discovery map" });
  await expect(map).toContainText("Series A");
  await expect(map).toContainText("Climate");
  await expect(map.getByRole("button", { name: /Northstar Bio/ })).toBeVisible();
  await map.getByRole("button", { name: /Northstar Bio/ }).click();
  await expect(page.getByRole("heading", { name: "Northstar Bio" })).toBeVisible();
});

test("preserves a targeted Markdown export retry after a temporary failure", async ({ page }) => {
  const company = { company_id: "company-export", name: "Export Recovery Co", website_url: null, sector: "Climate", stage: "Seed", pipeline_stage: "diligence", geography: "Berlin", updated_at: "2026-11-15T12:00:00Z" };
  let exportAttempts = 0;
  await openEmptyWorkspace(page);
  await page.route("**/api/vc/api/v1/companies/search**", (route) => route.fulfill({ json: { results: [company], next_cursor: null } }));
  await page.route("**/api/vc/api/v1/companies/company-export?organizationId=org-e2e", (route) => route.fulfill({ json: {
    company, evaluations: [{ evaluation_id: "evaluation-export", run_number: 2, status: "succeeded", result: { assessment_status: "Evidence review complete" }, created_at: "2026-11-15T12:00:00Z", completed_at: "2026-11-15T12:01:00Z", evidence: [], claims: [], artifacts: [] }], notes: [], decisions: [], tasks: [], ratings: [],
  } }));
  await page.route("**/api/vc/api/v1/companies/company-export/evaluations/evaluation-export/export**", async (route) => {
    exportAttempts += 1;
    if (exportAttempts === 1) return route.fulfill({ status: 503, json: { detail: "The package service is temporarily unavailable." } });
    return route.fulfill({ status: 200, contentType: "text/markdown", headers: { "content-disposition": 'attachment; filename="export-recovery.md"' }, body: "# Export Recovery Co" });
  });
  await page.reload();
  await page.getByRole("textbox", { name: "Search company names" }).fill("export");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("button", { name: /Export Recovery Co/ }).click();
  await expect(page.getByRole("heading", { name: "Export Recovery Co" })).toBeVisible();
  await page.getByRole("tab", { name: "Evaluations" }).click();
  await page.getByRole("button", { name: "Markdown" }).click();
  const error = page.getByRole("alert").filter({ hasText: "temporarily unavailable" });
  await expect(error).toBeVisible();
  const downloadPromise = page.waitForEvent("download");
  await error.getByRole("button", { name: "Try Markdown again" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("export-recovery.md");
  await expect(page.getByRole("status").filter({ hasText: "Markdown package downloaded" })).toBeVisible();
  expect(exportAttempts).toBe(2);
});

test("compares selected companies using human ratings and evidence while keeping partner decisions separate", async ({ page }) => {
  let sharedScenario: Record<string, unknown> | null = null;
  let conflictNextScenarioUpdate = false;
  await page.route("**/api/organizations**", (route) => route.fulfill({ json: { organization, organizations: [organization], role: "member" } }));
  await page.route("**/api/vc/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.includes("/decision-scenarios")) {
      if (route.request().method() === "GET") return route.fulfill({ json: { scenarios: sharedScenario ? [sharedScenario] : [] } });
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON() as { name: string; assumptions: Record<string, number>; company_ids: string[] };
        sharedScenario = { scenario_id: "scenario-1", ...body, version: 1, created_by: "user:morgan", updated_by: "user:morgan", created_at: "2026-11-16T00:00:00Z", updated_at: "2026-11-16T00:00:00Z" };
        return route.fulfill({ json: sharedScenario });
      }
      if (route.request().method() === "PUT") {
        if (conflictNextScenarioUpdate) {
          conflictNextScenarioUpdate = false;
          sharedScenario = { ...sharedScenario!, version: 2, updated_at: "2026-11-16T00:01:00Z" };
          return route.fulfill({ status: 409, json: { detail: { message: "Decision scenario changed", current_version: 2 } } });
        }
        const body = route.request().postDataJSON() as { name: string; assumptions: Record<string, number>; company_ids: string[] };
        sharedScenario = { ...sharedScenario!, ...body, version: Number(sharedScenario?.version ?? 1) + 1, updated_at: "2026-11-16T00:02:00Z" };
        return route.fulfill({ json: sharedScenario });
      }
      if (route.request().method() === "DELETE") {
        sharedScenario = null;
        return route.fulfill({ status: 204, body: "" });
      }
      return route.fulfill({ status: 204, body: "" });
    }
    if (path.endsWith("/companies/search")) return route.fulfill({ json: { results: [
      { company_id: "acme", name: "Acme Bio", sector: "Biotech", stage: "Seed", pipeline_stage: "Diligence", geography: "Berlin", updated_at: "2026-11-16T00:00:00Z" },
      { company_id: "orbit", name: "Orbit Labs", sector: "Climate", stage: "Pre-seed", pipeline_stage: "Sourcing", geography: "Oslo", updated_at: "2026-11-16T00:00:00Z" },
      { company_id: "pioneer", name: "Pioneer Systems", sector: "Materials", stage: "Seed", pipeline_stage: "Review", geography: "Tallinn", updated_at: "2026-11-16T00:00:00Z" },
    ], next_cursor: null } });
    if (path.endsWith("/companies/acme")) return route.fulfill({ json: {
      company: { company_id: "acme", name: "Acme Bio", sector: "Biotech", stage: "Seed", pipeline_stage: "Diligence", geography: "Berlin", profile: {}, version: 1 },
      evaluations: [{ evaluation_id: "eval-acme", run_number: 1, status: "succeeded", result: { founder_score: { value: 99 } }, created_at: "2026-11-16T00:00:00Z", completed_at: null,
        evidence: [{ evidence_id: "e1" }, { evidence_id: "e2" }, { evidence_id: "e3" }],
        claims: [{ claim_id: "c1", status: "supported", evidence_references: [{ evidence_id: "e1" }] }, { claim_id: "c2", status: "unverified", evidence_references: [] }], artifacts: [] }],
      ratings: [{ rating_id: "r1", score: 5, rater_name: "Morgan" }, { rating_id: "r2", score: 4, rater_name: "Sam" }],
      decisions: [{ decision_id: "d1", outcome: "pass", rationale: "Recorded after partner review", decided_by: "Morgan", decided_at: "2026-11-15T00:00:00Z", evaluation_id: "eval-acme" }],
      notes: [], tasks: [],
    } });
    if (path.endsWith("/companies/orbit")) return route.fulfill({ json: {
      company: { company_id: "orbit", name: "Orbit Labs", sector: "Climate", stage: "Pre-seed", pipeline_stage: "Sourcing", geography: "Oslo", profile: {}, version: 1 },
      evaluations: [{ evaluation_id: "eval-orbit", run_number: 1, status: "succeeded", result: { founder_score: { value: 1 } }, created_at: "2026-11-16T00:00:00Z", completed_at: null,
        evidence: [{ evidence_id: "oe1" }, { evidence_id: "oe2" }],
        claims: [{ claim_id: "oc1", status: "supported", evidence_references: [{ evidence_id: "oe1" }] }, { claim_id: "oc2", status: "supported", evidence_references: [{ evidence_id: "oe2" }] }], artifacts: [] }],
      ratings: [{ rating_id: "or1", score: 3, rater_name: "Morgan" }], decisions: [], notes: [], tasks: [],
    } });
    if (path.endsWith("/companies/pioneer")) return route.fulfill({ json: {
      company: { company_id: "pioneer", name: "Pioneer Systems", sector: "Materials", stage: "Seed", pipeline_stage: "Review", geography: "Tallinn", profile: {}, version: 1 },
      evaluations: [], ratings: [], decisions: [], notes: [], tasks: [],
    } });
    if (path.endsWith("/operations/overview")) return route.fulfill({ json: { generated_at: "2026-11-16T00:00:00Z", queue: {}, provider_usage_30d: { settled_usd: 0 }, provider_usage_outstanding: { reserved_usd: 0 }, provider_reviews_pending: 0, storage: {} } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Acme Bio" })).toBeVisible();
  await page.getByRole("button", { name: "Decision Lab", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Decision Lab" })).toBeVisible();
  await page.getByRole("button", { name: "Add Acme Bio" }).click();
  await expect(page.getByRole("article", { name: "Acme Bio scenario result" })).toContainText("Team rating");
  await expect(page.getByRole("article", { name: "Acme Bio scenario result" })).toContainText("Recorded partner decision");
  await expect(page.getByRole("article", { name: "Acme Bio scenario result" })).toContainText("Pass");
  await expect(page.getByText(/excludes AI evaluation scores and partner decisions/)).toBeVisible();
  const acmeResult = page.getByRole("article", { name: "Acme Bio scenario result" });
  await expect(acmeResult.locator(".decision-result-score > strong")).toHaveText("70");
  await page.getByRole("button", { name: "Add Orbit Labs" }).click();
  const ranked = page.locator(".decision-result");
  await expect(ranked).toHaveCount(2);
  await expect(ranked.nth(0)).toHaveAttribute("aria-label", "Orbit Labs scenario result");
  await page.getByRole("button", { name: "Conviction first" }).click();
  await expect(ranked.nth(0)).toHaveAttribute("aria-label", "Acme Bio scenario result");
  await page.getByRole("button", { name: "Evidence first" }).click();
  await expect(acmeResult.locator(".decision-result-score > strong")).toHaveText("62");
  await expect(acmeResult.locator(".decision-result-score > small")).toHaveText("27 + 35 pts");
  await expect(ranked.nth(0)).toHaveAttribute("aria-label", "Orbit Labs scenario result");
  await page.getByLabel("Scenario name").fill("Evidence first · Q4");
  await page.getByRole("button", { name: /Save shared/ }).click();
  await expect(page.getByRole("status")).toContainText("Scenario saved for your team");
  await expect(page.locator(".shared-scenario-list")).toContainText("Evidence first · Q4");
  await page.getByRole("button", { name: "Balanced" }).click();
  await page.locator(".shared-scenario-list li > button:first-child").click();
  await expect(page.getByLabel("Team conviction weight")).toHaveValue("30");
  await expect(page.getByRole("status")).toContainText("Loaded shared scenario");
  const convictionWeight = page.getByLabel("Team conviction weight");
  await convictionWeight.focus();
  await convictionWeight.press("ArrowRight");
  conflictNextScenarioUpdate = true;
  await page.getByRole("button", { name: "Update shared" }).click();
  await expect(page.locator(".scenario-feedback[role=alert]")).toContainText("Decision scenario changed");
  await expect(page.getByRole("status")).toContainText("Your current draft is preserved");
  await expect(convictionWeight).toHaveValue("35");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete shared scenario Evidence first · Q4" }).click();
  await expect(page.locator(".shared-scenario-list")).toHaveCount(0);
  await expect(page.getByRole("status")).toContainText("Removed “Evidence first · Q4”");
  await page.getByRole("button", { name: "Add Pioneer Systems" }).click();
  await expect(page.getByRole("article", { name: "Pioneer Systems not enough data" })).toContainText("Needs a completed evaluation with at least one claim, plus at least one team rating.");
  await page.screenshot({ path: "test-results/decision-lab.png", fullPage: true });
  await page.getByRole("button", { name: "Companies", exact: true }).click();
  await page.goBack();
  await expect(page.getByRole("button", { name: "Decision Lab", exact: true })).toHaveAttribute("aria-current", "page");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
});
