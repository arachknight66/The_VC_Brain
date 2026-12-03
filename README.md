# VC Brain

VC Brain is an evidence-grounded venture intelligence workspace for sourcing, company monitoring, and diligence. Its product direction is an expressive intelligence workspace: restrained, readable research surfaces with an electric lime accent and energetic Decision Lab interactions. It is intended to serve both a solo investor and a multi-person fund team.

## Current implementation status

This repository is an active pilot foundation, not yet an industry-ready or confidential-data-ready service. The versioned API now has signed user and organization assertions, membership checks, PostgreSQL RLS policies, explicit organization invitations, idempotent intake, job persistence primitives, cursor-based job events, and tenant-scoped company search. Live model output uses validated Pydantic contracts, and evidence claims must cite stored retrieved excerpts.

Important limits remain:

- All signed-in users now receive the API-backed `/api/v1` workspace for tenant-scoped discovery, sourcing review, company dossiers, diligence, collaboration, monitoring, and recovery. The old development workspace is unmounted, and `/api/workspace` returns `410` in every environment.
- Intake persists a queued job. A single-consumer PostgreSQL worker and atomic evaluation/evidence/usage persistence have been exercised against disposable local PostgreSQL; this does not validate production hosting or availability. `202 Accepted` still means only that the job was queued.
- PostgreSQL migrations, an all-tenant-table RLS smoke, and an encrypted PostgreSQL backup/restore drill have been exercised against disposable PostgreSQL 16. The latest local restore drill verified all 33 migrations and 41 forced-RLS tenant tables, reconciled organization/company/evaluation/evidence/metric counts, and confirmed restricted-runtime tenant reads with cross-tenant rows hidden. Encrypted private-object backup and guarded restore commands are implemented but not live-tested. A private production database, full resource/role authorization matrix, paired object-storage recovery, and production operations remain unverified.
- The old `vc_workspace_states` table remains only for explicit legacy import and rollback history; the current UI no longer reads or writes the whole-workspace JSON document. Product collaboration uses granular resources.
- The proposed Netlify, Render, and Supabase free-tier topology is best effort and has provider-specific sleep, quota, storage, and recovery limits. Review the [free-tier operating runbook](docs/runbooks/runbook_free_tier_operations.md) before creating a pilot deployment; no hosted service has been provisioned by this repository setup.
- Budget reservation and per-evaluation provider usage accounting are implemented behind operator-configured caps. Private Supabase Storage upload, bounded page-text extraction, tenant-scoped artifact metadata, authorized short-lived downloads, and atomic organization/platform storage reservations are implemented, but need live private-bucket verification. GPG-encrypted private-object backup and guarded restore commands are implemented but have not been exercised against a live project. Local OCR is configured for at most ten image-only pages per deck. After evaluation-budget reservation, bounded visual interpretation samples up to five PDF pages and stores page-linked, explicitly unverified observations. Live-provider behavior and OCR/vision accuracy on annotated decks remain unverified. Scheduled watchlist scans preserve before/after title and excerpt changes for stable source URLs as unverified search snapshots; new indexed sources use an encrypted Slack webhook through a durable, retryable outbox. No live Slack credential has been used for verification. PDF and Markdown evaluation packages are generated from authorized requests.
- Company dossiers now support evidence-linked tracked metrics, append-only human review, and threshold-crossing history. Only accepted crossings enter the durable Slack outbox; live Slack delivery and broader business-momentum interpretation remain unverified.
- Free hosting is best effort and cannot provide enterprise availability or benchmark-scale capacity.

See [the readiness report](docs/INDUSTRY_READINESS_REPORT.md) for the verified implementation boundary and remaining release gates.

PostgreSQL backup and restore scripts are documented in the [database recovery runbook](docs/runbooks/runbook_database_failover.md); they protect the database archive with GPG and require restore into an explicitly confirmed empty database. [Private deck storage backup and recovery](docs/runbooks/runbook_private_storage_recovery.md) archives all bucket objects with GPG and validates the full archive before restoring. A paired live restore exercise remains a pilot gate.

## Local development

### Backend and deterministic demo

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run_demo.py
```

`run_demo.py` uses clearly labeled synthetic data and does not call external model or search providers. To run the legacy development API:

```bash
uvicorn api.main:app --reload --port 8000
```

The legacy SQLite store and routes remain for local compatibility only. FastAPI legacy endpoints are disabled by default and require an explicit local enable flag plus a service token; the Compose development stack configures both while binding the API to loopback. Production always rejects the legacy routes.

### PostgreSQL product foundation

Use PostgreSQL 16 or later. Pre-create a dedicated runtime login with neither `SUPERUSER` nor `BYPASSRLS`. Use separate operator credentials for migrations and one-time bootstrap. Set the connection strings and exact runtime role name in a protected shell or secret manager; do not commit them. The migration command grants the runtime role only product table access; audit events are append-only for that role.

```bash
export VC_BRAIN_MIGRATION_DATABASE_URL='postgresql://migration-owner:...@localhost/vc_brain'
export VC_BRAIN_RUNTIME_DB_ROLE='vc_runtime'
python scripts/migrate_postgres.py

export VC_BRAIN_BOOTSTRAP_DATABASE_URL='postgresql://bootstrap-operator:...@localhost/vc_brain'
python scripts/bootstrap_organization.py \
  --name 'Example Fund' \
  --admin-email 'admin@example.com'
```

The bootstrap command creates one named administrator and leaves provider spending disabled. It is create-only. Remove the bootstrap credential after provisioning. Invite additional members from the workspace using the exact Google account email; roles are `member` or read-only `viewer`. Admins can set a fund-level daily/monthly spend guard and private-deck storage cap in the workspace; deck uploads stay disabled until the operator also sets `VC_BRAIN_STORAGE_MAX_BYTES` on the API. Platform caps are an operator-only action through `scripts/configure_platform_budget.py` with `VC_BRAIN_BUDGET_DATABASE_URL`; they remain disabled unless `--enable` is supplied. The per-evaluation reservation amount and current provider unit prices must be configured before live execution is enabled. Intake requires an explicit acknowledgment that the founder, company, and deck text may be sent to configured AI and indexed-search providers when both spending layers allow evaluation.

### Importing legacy SQLite data

The legacy importer defaults to a read-only dry-run. Choose the destination organization deliberately: never import the synthetic `data/demo/vc_brain.db` or `memory/vc_brain.db` into a customer organization. If retained, sample data belongs in a dedicated demo organization. The importer requires an active organization admin, preserves legacy identifiers in a tenant-scoped mapping ledger, stores imported claims as unverified, and does not overwrite a populated workspace. An apply run creates a GPG-encrypted source snapshot before changing PostgreSQL.

First inspect the intended source and destination using the non-superuser runtime connection:

```bash
export VC_BRAIN_DATABASE_URL='postgresql://vc_runtime:...@localhost/vc_brain'
python scripts/import_legacy_sqlite.py \
  --source /path/to/vc_brain.db \
  --source-key pilot-legacy-2026-11 \
  --organization-id 'operator-confirmed-org-id' \
  --actor-user-id 'active-admin-user-id'
```

Review the printed counts and fingerprint, reconcile them against the source, and confirm the organization mapping. To apply, first import the approved recipient public key into the operator's GPG keyring, then use a protected snapshot directory:

```bash
export VC_BRAIN_IMPORT_GPG_RECIPIENT='approved-backup-recipient'
install -d -m 700 /protected/vcbrain-import-snapshots
python scripts/import_legacy_sqlite.py \
  --source /path/to/vc_brain.db \
  --source-key pilot-legacy-2026-11 \
  --organization-id 'operator-confirmed-org-id' \
  --actor-user-id 'active-admin-user-id' \
  --snapshot-dir /protected/vcbrain-import-snapshots \
  --apply
```

Add `--workspace-json /path/to/workspace.json` only when that state is part of the approved migration. Keep the SQLite source unchanged; retain and verify the encrypted snapshot and its checksum; compare imported row counts, relationships, and sampled records before cutover. Re-running the same source and fingerprint is a no-op; changed input requires a new explicit source key. The importer does not automatically distribute global legacy data across organizations.

To run the bounded worker as a separate process, set `VC_BRAIN_WORKER_ORGANIZATION_IDS` to a comma-separated allowlist of organization IDs. Set `VC_BRAIN_EVALUATION_RESERVATION_USD`, `VC_BRAIN_OPENAI_INPUT_USD_PER_1M`, and `VC_BRAIN_OPENAI_OUTPUT_USD_PER_1M`; if Tavily is enabled, also set `VC_BRAIN_TAVILY_USD_PER_SEARCH`. Semantic embeddings additionally require `VC_BRAIN_ENABLE_SEMANTIC_SEARCH=true` and an operator-reviewed current `VC_BRAIN_OPENAI_EMBEDDING_USD_PER_1M`; they share platform and organization spend caps. Then run `python -m api.worker`. The same worker can run serially beside FastAPI when `VC_BRAIN_RUN_BOUNDED_WORKER=true`. Keep that option off unless the allowlist, caps, provider prices, and PostgreSQL configuration are in place. A sleeping free service can delay the queue; it does not lose committed jobs.

For organization-configured Slack notifications, set a stable `VC_BRAIN_WEBHOOK_ENCRYPTION_KEY` on the API and worker. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; protect it like a database key and keep it stable so stored integrations remain decryptable after restart or restore. Set `VC_BRAIN_WEB_BASE_URL` to the deployed app origin. Organization admins can configure a canonical `hooks.slack.com` incoming webhook in the workspace. The app stores only an encrypted webhook, sends minimal metadata and a private dossier link, and exposes failed delivery with an explicit retry. Do not paste the webhook into logs or tickets.

### Versioned API and web app

Configure the API with `VC_BRAIN_DATABASE_URL` and `VC_BRAIN_INTERNAL_JWT_SECRET`. Tenant-scoped transactions use a bounded process-local PostgreSQL pool; `VC_BRAIN_DB_POOL_MIN_SIZE` and `VC_BRAIN_DB_POOL_MAX_SIZE` control its per-process connection range (defaults 2/20). Configure the web app with the same `VC_BRAIN_INTERNAL_JWT_SECRET`, `VC_BRAIN_BACKEND_URL`, `AUTH_SECRET`, and Google OAuth credentials. The web tier forwards requests to FastAPI and does not connect to PostgreSQL. The shared signing secret must contain at least 32 bytes. See [.env.example](.env.example) for backend and OAuth settings.

For private pitch uploads, create a **private** Supabase Storage bucket named by `VC_BRAIN_STORAGE_BUCKET` (default `vc-brain-private-decks`), configure its file limit to 10 MB, and select Frankfurt when creating the project to keep default storage there. Set `VC_BRAIN_SUPABASE_URL` and `VC_BRAIN_SUPABASE_SERVICE_KEY` on the FastAPI service only; never add the service key to Next.js public variables or browser code. Supabase documents that server-side S3 access keys bypass Storage RLS, so this API verifies active organization membership and looks up every artifact under that organization before issuing a five-minute signed download link. If the project or AI/search providers process data elsewhere, the intake disclosure still applies. [Supabase private buckets](https://supabase.com/docs/guides/storage/buckets/fundamentals), [S3 authentication](https://supabase.com/docs/guides/storage/s3/authentication)

Production intake accepts a PDF, TXT, or Markdown file up to 10 MB. PDF extraction runs in a resource-limited subprocess and accepts at most 50 pages and 950 KB of extracted text. Extracted text remains in a tenant-scoped page table with its extraction method; the original file is stored in the private bucket. The API Docker build installs local Tesseract OCR for up to ten blank pages per deck, and marks OCR text for reviewer verification. OCR pages beyond the limit and image pages that could not be read are labeled in the dossier. Image-only pages still require an accessible text export when OCR is unavailable or produces no text; chart interpretation is not implemented. Password-protected PDFs are rejected with a correction path. Deck uploads also require the server-only `VC_BRAIN_STORAGE_MAX_BYTES` platform ceiling and an organization cap set by an admin. Both caps are enforced with an atomic PostgreSQL reservation before upload; zero or unset disables new uploads. Reservations commit with the artifact/job transaction and release on known upload failures. GPG-encrypted private-object backup and guarded restore commands are available, but need a live-project paired recovery exercise.

Tenant-scoped API transactions use a bounded per-process PostgreSQL connection pool. Tune `VC_BRAIN_DB_POOL_MIN_SIZE` and `VC_BRAIN_DB_POOL_MAX_SIZE` to the deployment database connection limit; each API/worker process can open up to its configured maximum. The default maximum is 20 connections per process.

```bash
cd frontend
npm ci
npm run dev
```

The invitation acceptance page requires a signed-in Google account matching the invitation email. Organization membership is granted only by the explicit bootstrap or invitation path; an email domain alone does not grant membership.

### Docker Compose local stack

The root `compose.yaml` runs PostgreSQL 16 with pgvector, the FastAPI service, and the Next.js development server. The worker and schema migrator are opt-in profiles. The default database passwords and signing secrets are local-development values; replace them before any shared or deployed use. The database listens only on `127.0.0.1` and persists in a named volume.

Private search is available at `GET /api/v1/companies/semantic-search?q=...`; it searches tenant company profiles and successful evaluation summaries with PostgreSQL full-text ranking by default. Vector ranking requires `use_embeddings=true` plus `external_processing_acknowledged=true`, an explicit operator opt-in, an API key, configured embedding unit price, and available platform and organization budget. An administrator or member can explicitly enqueue one company or evaluation summary for indexing with `POST /api/v1/companies/{company_id}/semantic-index`, an `Idempotency-Key`, and `external_processing_acknowledged: true`; job status is available from `/api/v1/jobs/{job_id}`. Indexing sends the selected summary and semantic search sends the query to OpenAI. Existing summaries are not backfilled automatically. When vectors are unavailable, search reports its embedding status and uses lexical ranking. Uncertain provider outcomes retain the reserved estimate and require a new explicit request; embedding calls do not retry automatically.

```bash
cp .env.example .env
# Add Google OAuth credentials to .env if you want to exercise sign-in.
docker compose up --build -d postgres
docker compose --profile tools run --rm migrate
docker compose --profile tools run --rm bootstrap --name 'Local Fund' --admin-email 'you@example.com'
docker compose up --build -d api web
```

The bootstrap command prints the organization ID. Add it to `.env` as `VC_BRAIN_WORKER_ORGANIZATION_IDS` to run the explicit worker profile:

```bash
docker compose --profile worker up --build -d worker
```

Open `http://localhost:3000`; FastAPI liveness is at `http://localhost:8000/health` and database/schema readiness is at `http://localhost:8000/ready`. API, worker, and frontend source folders are mounted for local editing. After changing frontend dependencies, run `docker compose exec web npm ci`. Live provider work still requires the operator and organization spending caps, reservation, and provider prices described above. Stop the stack with `docker compose down`; this keeps the local PostgreSQL volume.

## Architecture map

- `agents/`, `utils/`: evidence collection and validated model output contracts.
- `memory/`: current domain objects and legacy SQLite compatibility store.
- `api/v1.py`, `api/identity.py`, `api/database.py`, `api/jobs.py`, `api/worker.py`, `api/notification_worker.py`, `api/notifications.py`, `api/evaluation_persistence.py`: versioned API, signed identity, membership/RLS context, durable job and notification workers, and atomic result persistence.
- `migrations/postgres/`: initial tenant-scoped PostgreSQL product schema.
- `compose.yaml`, `docker/`, `frontend/Dockerfile`: local PostgreSQL/pgvector, API, web, migration, and worker development services.
- `scripts/`: schema migration and explicit organization bootstrap commands.
- `frontend/app/api/vc/[...path]/route.ts`: authenticated server-side API forwarding; versioned requests receive short-lived signed identity assertions.
- `frontend/types/api.generated.ts`: TypeScript contracts generated from FastAPI OpenAPI; CI checks for drift.
- `frontend/app/accept-invitation/`: authenticated one-time invitation acceptance flow.
- `frontend/app/product-workspace.tsx`: production tenant-scoped sourcing, company search, diligence, collaboration, and recovery UX.
- `frontend/app/vc-workspace.tsx`: unmounted legacy workspace retained as dead source during final migration cleanup.
- `docs/INDUSTRY_READINESS_REPORT.md`: implementation audit and pilot gates.

## Verification

Current local verification includes 456 backend tests, ESLint, 23 source-contract checks, TypeScript checking, generated API type verification, and 71 Playwright workflows. Browser coverage includes five screenshot baselines across themes and densities, a search-outage state, searchable Field Guide recovery and keyboard flows, administrator/member/viewer control coverage, and member-versus-viewer task, dossier, and watchlist interactions. A focus regression also verifies the initial company search cannot replace the empty-state intake trigger while its dialog is open. The semantic-search browser cases verify external-processing disclosure, honest lexical fallback, and viewer restrictions on indexing. Slack delivery recovery now distinguishes an accepted retry from a failed status refresh and offers a separate status refresh action. Two independent signed-in browser contexts now verify concurrent memo edits and task edits, conflict comparison, and preservation/rebasing of the losing draft. Organization archives include confirmed company aliases and tracked metric definitions, evidence-linked observations, review notes, and crossing history. The current production build is verified separately from the running review preview. PostgreSQL 16 migrations 0001–0034 were applied to a fresh disposable instance; the two-tenant API/RLS smoke covers 41 forced-RLS tables through migration 0034 and verifies multi-organization selection, database-derived roles, and rejection of foreign organization IDs, while migration 0031 adds a 39th forced-RLS semantic-usage ledger with restricted-runtime checks for shared caps and denied direct table reads. A real-PostgreSQL organization lifecycle smoke verified exact-name confirmation, the seven-day recovery deadline, immediate API lockout, and admin restoration with the restricted runtime role. The encrypted database restore drill now covers migrations through 0033 and all 41 forced-RLS tenant tables, reconciles sampled company and metric counts, and confirms restored tenant metric reads with cross-tenant rows hidden. Paired private-object and hosted recovery remain unverified. See the readiness report for detailed coverage.

A local warm search benchmark used 500,000 synthetic companies and 250 paced sessions, each making four searches with a two-second think time. The 1,000 requests completed without errors at 90.41 requests/second with p95 latency of 14.62 ms. A synchronized 250-request burst completed with p95 latency of 1.859 s. Neither result establishes hosted capacity. A read-only benchmark CLI and staging runbook are available.

A separate disposable PostgreSQL 16 run completed 1,000 synthetic queue jobs with eight workers, zero failures, and fixed 25 ms mocked provider latency at 222.96 jobs/second. This exercises database-backed enqueue, lease/fencing, stage checkpoint, and completion operations; it does not run the evaluation pipeline or call providers. The measured queue-wait p95 was 4.36 s. Neither local benchmark establishes hosted capacity. See the [queue benchmark runbook](docs/runbooks/runbook_job_queue_capacity_benchmark.md).

Remaining gates include live Supabase and paired hosted recovery, actual Slack delivery, the complete resource/role matrix, administrator archive export against private storage, annotated OCR/visual interpretation accuracy and live vision-provider verification, broader mobile and long-content zoom/reflow accessibility plus reduced-motion workflows, cold-start and hosted capacity measurements, and benchmarks that exercise complete evaluation workloads.
