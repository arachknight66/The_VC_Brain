import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import test from "node:test";

async function readBackendV1Source() {
  const routerDir = new URL("../../api/routers/", import.meta.url);
  const routerFiles = (await readdir(routerDir)).filter((name) => name.endsWith(".py")).sort();
  const files = [
    new URL("../../api/v1.py", import.meta.url),
    new URL("../../api/deps.py", import.meta.url),
    new URL("../../api/schemas/v1.py", import.meta.url),
    ...routerFiles.map((name) => new URL(name, routerDir)),
  ];
  return (await Promise.all(files.map((file) => readFile(file, "utf8")))).join("\n");
}

async function readWorkspaceSource() {
  const files = [
    new URL("../app/product-workspace.tsx", import.meta.url),
    new URL("../features/workspace/types.ts", import.meta.url),
    new URL("../features/workspace/preferences.tsx", import.meta.url),
    new URL("../features/admin/team-access.tsx", import.meta.url),
    new URL("../features/admin/organization-lifecycle.tsx", import.meta.url),
    new URL("../features/diligence/company-task-editor.tsx", import.meta.url),
    new URL("../features/diligence/memo-revision-panel.tsx", import.meta.url),
  ];
  return (await Promise.all(files.map((file) => readFile(file, "utf8")))).join("\n");
}

test("defines layered theme and component tokens for the expressive workspace", async () => {
  const css = await readFile(new URL("../app/globals.css", import.meta.url), "utf8");
  assert.match(css, /--primitive-ink-900:/);
  assert.match(css, /--color-text-primary:\s*var\(--primitive-ink-900\)/);
  assert.match(css, /--space-4:/);
  assert.match(css, /--font-size-body:\s*14px/);
  assert.match(css, /font-size:\s*var\(--font-size-body\)/);
  assert.match(css, /--radius-control:/);
  assert.match(css, /--button-primary-bg:\s*var\(--primitive-cobalt-600\)/);
  assert.match(css, /\.primary-button\s*\{[^}]*background:\s*var\(--button-primary-bg\)/s);
  assert.match(css, /color-scheme:\s*light;/);
  assert.doesNotMatch(css, /html\[data-theme="dark"\]/);
});

test("declares the multi-provider sign-in boundary for anonymous users", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  const landing = await readFile(new URL("../features/landing/landing-page.tsx", import.meta.url), "utf8");
  const productTour = await readFile(new URL("../features/landing/product-tour.tsx", import.meta.url), "utf8");
  const signInPanel = await readFile(new URL("../features/auth/sign-in-panel.tsx", import.meta.url), "utf8");
  const landingSurface = `${page}\n${landing}\n${productTour}`;
  assert.match(landingSurface, /The VC Brain/);
  assert.match(landingSurface, /Start a workspace/);
  assert.match(signInPanel, /Continue with Google/);
  assert.match(signInPanel, /Continue with Microsoft/);
  assert.match(signInPanel, /Send magic sign-in link/);
  assert.match(landingSurface, /Illustrative dossier · not live research/);
  assert.match(page, /api\/auth\/google\/start/);
  assert.match(page, /api\/auth\/microsoft\/start/);
  assert.match(page, /dynamic = "force-dynamic"/);
});

test("gives no session before an emailed confirmation", async () => {
  const register = await readFile(new URL("../app/api/auth/email/register/route.ts", import.meta.url), "utf8");
  const confirm = await readFile(new URL("../app/api/auth/email/confirm/route.ts", import.meta.url), "utf8");
  const microsoft = await readFile(new URL("../app/api/auth/microsoft/callback/route.ts", import.meta.url), "utf8");
  assert.doesNotMatch(register, /createAppSession|setAppSessionCookie/);
  assert.match(register, /const \{ binding, \.\.\.publicData \} = result\.data/);
  assert.match(register, /Response\.json\(publicData/);
  assert.match(confirm, /REGISTRATION_BINDING_COOKIE/);
  assert.match(microsoft, /api\/v1\/auth\/oauth\/resolve/);
  assert.doesNotMatch(microsoft, /createAppSession\(identity/);
});

test("uses tenant-scoped signal review and explicit diligence intake", async () => {
  const api = await readBackendV1Source();
  const migration = await readFile(new URL("../../migrations/postgres/0016_signal_review_attribution.sql", import.meta.url), "utf8");
  assert.match(api, /def list_sourcing_signals/);
  assert.match(api, /def review_sourcing_signals/);
  assert.match(api, /reviewed_by/);
  assert.match(api, /reviewed sourcing signals/);
  assert.match(api, /_require_writer\(request\)/);
  assert.match(api, /vc_signal_previews/);
  assert.match(api, /expires_at>now\(\)/);
  assert.match(migration, /reviewed_at timestamptz/);
});

test("enforces authenticated multi-user workspace persistence", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  const appAuth = await readFile(new URL("../app/app-auth.ts", import.meta.url), "utf8");
  const googleAuth = await readFile(new URL("../app/google-auth.ts", import.meta.url), "utf8");
  const authStart = await readFile(new URL("../app/api/auth/google/start/route.ts", import.meta.url), "utf8");
  const authCallback = await readFile(new URL("../app/api/auth/google/callback/route.ts", import.meta.url), "utf8");
  const proxyRoute = await readFile(new URL("../app/api/vc/[...path]/route.ts", import.meta.url), "utf8");
  const postgresSchema = await readFile(new URL("../../migrations/postgres/0001_product_core.sql", import.meta.url), "utf8");
  const frontendReadme = await readFile(new URL("../README.md", import.meta.url), "utf8");
  const packageJson = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
  const vercel = JSON.parse(await readFile(new URL("../../vercel.json", import.meta.url), "utf8"));
  assert.match(page, /getAppUser/);
  assert.match(appAuth, /getGoogleUser/);
  assert.match(googleAuth, /createRemoteJWKSet/);
  assert.match(googleAuth, /GOOGLE_ALLOWED_EMAILS/);
  assert.match(googleAuth, /GOOGLE_WORKSPACE_DOMAIN/);
  assert.match(googleAuth, /GOOGLE_ALLOW_ANY_ACCOUNT/);
  assert.match(googleAuth, /split\(\/\[\\s,;\]\+\//);
  assert.match(googleAuth, /email_verified/);
  assert.match(authStart, /code_challenge_method/);
  assert.match(authStart, /S256/);
  assert.match(authStart, /GOOGLE_SESSION_COOKIE/);
  assert.match(authStart, /select_account/);
  assert.match(authCallback, /Invalid Google login state/);
  assert.match(authCallback, /error_description/);
  assert.match(authCallback, /verifyGoogleIdToken/);
  const signInSource = await readFile(new URL("../features/auth/sign-in-panel.tsx", import.meta.url), "utf8");
  assert.match(signInSource, /Continue with Google/);
  assert.match(signInSource, /prefetch=\{false\}/);
  assert.match(page, /return <ProductWorkspace currentUser=\{user\} \/>/);
  assert.doesNotMatch(page, /VCWorkspace|VC_BRAIN_PRODUCT_PREVIEW|NODE_ENV === "production"/);
  assert.match(proxyRoute, /VC_BRAIN_BACKEND_URL/);
  assert.equal(vercel.framework, "nextjs");
  assert.equal(vercel.outputDirectory, "frontend/.next");
  assert.doesNotMatch(frontendReadme, /DATABASE_URL/);
  assert.equal(packageJson.dependencies["drizzle-orm"], undefined);
  assert.equal(packageJson.dependencies.postgres, undefined);
  assert.equal(packageJson.devDependencies["drizzle-kit"], undefined);
  assert.match(postgresSchema, /ENABLE ROW LEVEL SECURITY/);
  assert.match(postgresSchema, /FORCE ROW LEVEL SECURITY/);
  assert.match(postgresSchema, /CREATE TABLE IF NOT EXISTS vc_invitations/);
});

test("routes every signed-in user through tenant-scoped product APIs", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  const product = await readFile(new URL("../app/product-workspace.tsx", import.meta.url), "utf8");
  const organizations = await readFile(new URL("../app/api/organizations/route.ts", import.meta.url), "utf8");
  const proxy = await readFile(new URL("../app/api/vc/[...path]/route.ts", import.meta.url), "utf8");
  const invitation = await readFile(new URL("../app/accept-invitation/accept-invitation.tsx", import.meta.url), "utf8");
  assert.match(page, /return <ProductWorkspace currentUser=\{user\} \/>/);
  assert.doesNotMatch(page, /VCWorkspace|VC_BRAIN_PRODUCT_PREVIEW/);
  assert.match(product, /api\/v1\/companies\/search/);
  assert.match(product, /api\/v1\/companies\/\$\{encodeURIComponent\(companyId\)\}/);
  assert.match(product, /endpoint = deckFile \? "intake\/upload" : "intake"/);
  assert.match(product, /Idempotency-Key/);
  assert.match(product, /duplicate_candidates|duplicateCandidates/);
  assert.match(product, /role !== "viewer"/);
  assert.match(product, /Saved safely/);
  assert.match(organizations, /api\/v1\/organizations/);
  assert.match(organizations, /setAudience\("vc-brain-api"\)/);
  assert.doesNotMatch(organizations, /resolveOrganizationAccess|getDb/);
  assert.doesNotMatch(proxy, /resolveOrganizationAccess/);
  assert.match(invitation, /replaceState/);
  assert.match(invitation, /api\/v1\/invitations\/accept/);
});

test("removes all legacy routes and non-versioned API forwarding", async () => {
  const proxy = await readFile(new URL("../app/api/vc/[...path]/route.ts", import.meta.url), "utf8");
  const api = await readFile(new URL("../../api/main.py", import.meta.url), "utf8");
  assert.match(proxy, /Only versioned \/api\/v1 organization endpoints are supported/);
  assert.doesNotMatch(proxy, /x-vc-brain-service-token/);
  assert.doesNotMatch(api, /from api\.routes import/);
  assert.doesNotMatch(api, /VC_BRAIN_LEGACY_API_ENABLED/);
  assert.doesNotMatch(proxy, /VC_BRAIN_LEGACY_DEMO_MODE/);
  assert.doesNotMatch(api, /VC_BRAIN_LEGACY_DEMO_MODE/);
});

test("gives empty production workspaces role-aware first steps without invented records", async () => {
  const workspace = await readWorkspaceSource();
  const styles = await readFile(new URL("../app/globals.css", import.meta.url), "utf8");
  assert.match(workspace, /className="first-run-panel"/);
  assert.match(workspace, /role === "viewer" \? "Your team’s research will show up here\./);
  assert.match(workspace, /role === "admin" \? "Invite your team"/);
  assert.match(workspace, /This workspace is live and starts empty\. No sample companies or research are shown\./);
  assert.match(workspace, /setIntakeOpen\(true\)/);
  assert.match(styles, /\.first-run-steps/);
});

test("provides structured discovery and attributed shared dossier notes", async () => {
  const workspace = await readWorkspaceSource();
  const notesMigration = await readFile(new URL("../../migrations/postgres/0002_company_notes.sql", import.meta.url), "utf8");
  const decisionsMigration = await readFile(new URL("../../migrations/postgres/0003_ic_decisions.sql", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  assert.match(workspace, /Filter by sector/);
  assert.match(workspace, /Filter by stage/);
  assert.match(workspace, /saved-searches/);
  assert.match(workspace, /Shared notes/);
  assert.match(workspace, /Record IC decision/);
  assert.match(workspace, /downloadIcPackage/);
  assert.match(workspace, /Try \{failedExport\.format/);
  assert.match(workspace, /Your draft is still here/);
  assert.match(notesMigration, /FORCE ROW LEVEL SECURITY/);
  assert.match(notesMigration, /UNIQUE \(organization_id, idempotency_key\)/);
  assert.match(decisionsMigration, /FORCE ROW LEVEL SECURITY/);
  assert.match(decisionsMigration, /continue_diligence/);
  assert.match(api, /export_ic_package/);
  assert.match(api, /Content-Disposition/);
});

test("shows outage-aware scheduled watchlist observations and safe source links", async () => {
  const workspace = await readWorkspaceSource();
  const changeComponent = await readFile(new URL("../features/monitoring/watchlist-change.tsx", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  const migration = await readFile(new URL("../../migrations/postgres/0007_watchlist_observations.sql", import.meta.url), "utf8");
  const changesMigration = await readFile(new URL("../../migrations/postgres/0008_watchlist_source_changes.sql", import.meta.url), "utf8");
  const worker = await readFile(new URL("../../api/worker.py", import.meta.url), "utf8");
  assert.match(workspace, /Source unavailable/);
  assert.match(workspace, /Refresh stopped by spend limit/);
  assert.match(workspace, /Search provider not configured/);
  assert.match(workspace, /Checked · no indexed results/);
  assert.match(workspace, /Next \$\{dateLabel\(item\.next_refresh_at\)\}/);
  assert.match(workspace, /safeHref\(result\.url\)/);
  assert.match(api, /LEFT JOIN LATERAL/);
  assert.match(api, /latest_observed_at/);
  assert.match(migration, /CREATE TABLE IF NOT EXISTS vc_watchlist_observations/);
  assert.match(migration, /FORCE ROW LEVEL SECURITY/);
  assert.match(changesMigration, /change_summary jsonb/);
  assert.match(worker, /enqueue_due_watchlist_refreshes/);
  assert.match(worker, /process_watchlist_refresh/);
  assert.match(worker, /status=\"unavailable\"/);
  assert.match(worker, /does not establish business momentum/);
  assert.match(changeComponent, /New indexed sources observed/);
  assert.match(changeComponent, /change\.interpretation/);
  assert.match(changeComponent, /removed_sources/);
  assert.match(workspace, /Last successful check/);
  assert.match(api, /latest_change/);
  assert.match(api, /last_success_results/);
});

test("configures encrypted organization Slack alerts and exposes safe retry status", async () => {
  const slack = await readFile(new URL("../features/operations/slack-notifications.tsx", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  const crypto = await readFile(new URL("../../api/notifications.py", import.meta.url), "utf8");
  const worker = await readFile(new URL("../../api/notification_worker.py", import.meta.url), "utf8");
  const migration = await readFile(new URL("../../migrations/postgres/0009_slack_notifications.sql", import.meta.url), "utf8");
  assert.match(slack, /Configure Slack/);
  assert.match(slack, /Delivery failed/);
  assert.match(slack, /Notification queued for retry/);
  assert.match(slack, /Delivery status could not be refreshed/);
  assert.match(slack, /const \[alertsResponse, integrationResponse\] = await Promise\.all/);
  assert.match(api, /@router\.put\("\/integrations\/slack"\)/);
  assert.match(api, /@router\.post\("\/notifications\/\{notification_id\}\/retry"\)/);
  assert.match(crypto, /Fernet/);
  assert.match(crypto, /hooks\.slack\.com/);
  assert.match(worker, /FOR UPDATE SKIP LOCKED/);
  assert.match(worker, /allow_redirects=False/);
  assert.match(migration, /vc_slack_integrations/);
  assert.match(migration, /lease_expires_at/);
});

test("provides attributed, versioned diligence tasks with tenant isolation", async () => {
  const workspace = await readWorkspaceSource();
  const migration = await readFile(new URL("../../migrations/postgres/0004_company_tasks.sql", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  assert.match(workspace, /Shared diligence queue/);
  assert.match(workspace, /Add diligence task/);
  assert.match(workspace, /Update \$\{task\.title\} status/);
  assert.match(workspace, /Reload dossier/);
  assert.match(workspace, /task changed in another session/i);
  assert.match(workspace, /function CompanyTaskEditor/);
  assert.match(workspace, /Apply my edits to latest version/);
  assert.match(workspace, /Compare your task draft with the latest saved task/);
  assert.match(workspace, /Use latest task/);
  assert.match(workspace, /isOrganizationActive/);
  assert.match(api, /@router\.post\("\/companies\/\{company_id\}\/tasks"/);
  assert.match(api, /@router\.patch\("\/companies\/\{company_id\}\/tasks\/\{task_id\}"/);
  assert.match(api, /current_version/);
  assert.match(api, /current_task/);
  assert.match(api, /active member of this organization/);
  assert.match(migration, /FOREIGN KEY \(organization_id, company_id\)/);
  assert.match(migration, /FOREIGN KEY \(organization_id, assigned_to\)[\s\S]*REFERENCES vc_memberships\(organization_id, user_id\)/);
  assert.match(migration, /FORCE ROW LEVEL SECURITY/);
  assert.match(migration, /CHECK \(status IN \('open', 'in_progress', 'blocked', 'done'\)\)/);
});

test("records collaborative conviction ratings with conflict-safe updates", async () => {
  const workspace = await readWorkspaceSource();
  const ratingPanel = await readFile(new URL("../features/diligence/company-rating-panel.tsx", import.meta.url), "utf8");
  const migration = await readFile(new URL("../../migrations/postgres/0005_company_ratings.sql", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  assert.match(workspace, /CompanyRatingPanel/);
  assert.match(workspace, /ratings=\{selectedCompany\.ratings/);
  assert.match(ratingPanel, /Team conviction/);
  assert.match(ratingPanel, /Apply my draft to latest version/);
  assert.match(ratingPanel, /if \(!isOrganizationActive\(\)\) return;/);
  assert.match(api, /@router\.put\("\/companies\/\{company_id\}\/rating"\)/);
  assert.match(api, /current_version/);
  assert.match(api, /"ratings": \[/);
  assert.match(migration, /UNIQUE \(organization_id, company_id, rater_user_id\)/);
  assert.match(migration, /FORCE ROW LEVEL SECURITY/);
});

test("tracks investment pipeline stage separately from company funding round", async () => {
  const workspace = await readWorkspaceSource();
  const migration = await readFile(new URL("../../migrations/postgres/0006_company_pipeline_stage.sql", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  assert.match(workspace, /Investment stage/);
  assert.match(workspace, /Funding round stays separate/);
  assert.match(workspace, /Apply stage to latest version/);
  assert.match(workspace, /isOrganizationActive/);
  assert.match(api, /@router\.patch\("\/companies\/\{company_id\}\/pipeline-stage"\)/);
  assert.match(api, /Company pipeline stage changed in another session/);
  assert.match(migration, /ADD COLUMN IF NOT EXISTS pipeline_stage text/);
});

test("forwards browser PATCH updates through the authenticated API proxy", async () => {
  const proxy = await readFile(new URL("../app/api/vc/[...path]/route.ts", import.meta.url), "utf8");
  assert.match(proxy, /export const PATCH = proxy/);
});

test("uploads private decks through the versioned API with page-level review", async () => {
  const workspace = await readWorkspaceSource();
  const artifactReview = await readFile(new URL("../features/diligence/artifact-review.tsx", import.meta.url), "utf8");
  const api = await readBackendV1Source();
  const storage = await readFile(new URL("../../api/private_storage.py", import.meta.url), "utf8");
  assert.match(workspace, /intake\/upload/);
  assert.match(workspace, /10 MB and 50 PDF pages/);
  assert.match(workspace, /Open deck page \{claim\.source_page_number\}/);
  assert.match(workspace, /<ArtifactReview/);
  assert.match(artifactReview, /Page \{item\.page_number\}/);
  assert.match(artifactReview, /OCR text, verify against original/);
  assert.match(artifactReview, /Retry secure link/);
  assert.match(artifactReview, /scrollIntoView/);
  assert.match(api, /@router\.post\("\/intake\/upload"/);
  assert.match(api, /@router\.get\("\/artifacts\/\{artifact_id\}\/download"\)/);
  assert.match(api, /@router\.get\("\/artifacts\/\{artifact_id\}\/pages"\)/);
  assert.match(storage, /The configured artifact bucket must be private/);
  assert.match(storage, /expires_seconds: int = 300/);
});

test("provides tenant-scoped versioned memo editing with explicit conflict recovery", async () => {
  const workspace = await readWorkspaceSource();
  const styles = await readFile(new URL("../app/globals.css", import.meta.url), "utf8");
  assert.match(workspace, /evaluations\/\$\{encodeURIComponent\(evaluation\.evaluation_id\)\}\/memo-revisions\?organizationId=\$\{encodeURIComponent\(organizationId\)\}/);
  assert.match(workspace, /expected_version: baseVersion, content: \{ markdown: submitted \}/);
  assert.match(workspace, /typed\.status === 409/);
  assert.match(workspace, /current_version/);
  assert.match(workspace, /Your draft is still here/);
  assert.match(workspace, /Use newest revision/);
  assert.match(workspace, /Keep my draft on latest/);
  assert.match(workspace, /memo-conflict-comparison/);
  assert.match(workspace, /Latest saved version v/);
  assert.match(workspace, /role === "viewer"/);
  assert.match(workspace, /author_id/);
  assert.match(workspace, /dateLabel\(revision\.created_at\)/);
  assert.match(workspace, /accessRevoked\.current\(\)/);
  assert.match(styles, /\.memo-revision-panel/);
  assert.match(styles, /\.memo-conflict/);
});

test("requires an exact organization-name confirmation and exposes deletion recovery", async () => {
  const workspace = await readWorkspaceSource();
  assert.match(workspace, /function ProductOrganizationLifecycle/);
  assert.match(workspace, /method: "DELETE"/);
  assert.match(workspace, /body: JSON\.stringify\(\{ confirmation: organization\.name \}\)/);
  assert.match(workspace, /confirmation\.trim\(\) !== organization\.name/);
  assert.match(workspace, /Schedule deletion/);
  assert.match(workspace, /Restore organization/);
  assert.match(workspace, /seven-day recovery window/);
  assert.match(workspace, /purge_after/);
  assert.match(workspace, /ProductOrganizationLifecycle key=/);
  assert.match(workspace, /onPendingChange: \(organizationId: string/);
  assert.match(workspace, /status === 423 \|\| typed\.code === "organization_deletion_pending"/);
  assert.match(workspace, /organization\?\.deletion_status === "pending"/);
  assert.match(workspace, /organization\.deletion_status !== "pending" && <section className="product-workarea"/);
  assert.match(workspace, /type OrganizationPurgeJob/);
  assert.match(workspace, /Last cleanup attempt needs a retry/);
  assert.match(workspace, /failure_detail/);
  assert.match(workspace, /Next worker attempt:/);
});
