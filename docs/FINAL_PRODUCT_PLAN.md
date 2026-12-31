# VC Brain — Final Product Master Plan

> **Superseded, December 2026:** the product is a free demo. Paid tiers, upgrade requests and Stripe (Phase 3 and Phase 6, Track A) were removed. Every workspace has the same monthly allowance.

This master plan maps every step required to take **VC Brain** from its current uncommitted multi-tenant v1 pilot foundation to a public, self-serve **Tiered PLG SaaS** product—structured for a solo builder working sequentially with AI assistance.

---

## 1. Locked Product & Architecture Decisions

| Decision Area | Locked Choice | Direct Architectural Impact |
|---|---|---|
| **Target Product** | Commercial SaaS GA (Tiered PLG: Solo Angels → Small Funds → Institutional/Corporate VC) | Must replace operator-bootstrapped single-pilot assumptions with self-serve onboarding, dynamic multi-tenant worker polling, and plan-based entitlements. |
| **Launch Gate** | **Fast Public Beta Gate** | Ship after live Supabase Storage/DB, live Slack, live OpenAI/Tavily, and basic GPG backup/restore are verified. Defer the 50-deck annotated benchmark, formal SOC 2/legal compliance, and microVM PDF sandboxing to Post-Launch (Phase 6). |
| **Hosting Stack** | **Vercel** (Next.js) + **Render Free** (FastAPI + bounded worker) + **Supabase Free** (Postgres 16/pgvector + private Storage) | Realign [vercel.json](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/vercel.json) (frontend-only) and [render.yaml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/render.yaml); remove [netlify.toml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/netlify.toml). Engineer explicitly for 15-min Render spin-down, 500 MB DB cap, 1 GB storage cap, and 7-day Supabase pause. |
| **Authentication** | Keep custom Next.js → FastAPI HS256 JWT proxy; add **Email/Password + Magic Link** & **Microsoft/Entra OAuth** alongside Google + **Self-Serve Org Creation** | Generalize [google-auth.ts](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/google-auth.ts) into a provider-agnostic session layer; add Postgres auth/token tables (`0035`) and transactional email delivery. Defer Enterprise SAML/SCIM to Phase 6. |
| **Monetization** | **Subscription & Plan section with NO payment gateway yet** | Implement plan tiers (`free`, `pro`, `team`, `enterprise`), quota/entitlement enforcement wired to existing atomic Postgres spend/storage caps, and a full Subscription UI + upgrade/waitlist CTA. Plug Stripe in cleanly in Phase 6. |
| **New Core Features** | Wire **Investor Chat** (persistent, org-shared per dossier in Postgres with RLS) + **Natural-Language Query Agent** into `/api/v1` | Upgrade [investor_chat_agent.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/agents/investor_chat_agent.py) and [query_agent.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/agents/query_agent.py) to strict Pydantic contracts, budget reservations, RLS-protected Postgres persistence/queries, and lexical fallback. |
| **Codebase Hygiene** | **Full Legacy Purge + Modular Refactor** | Commit current work as a safety baseline, delete all legacy SQLite/Streamlit/demo/mockup/stale files, unify Python requirements, and decompose [api/v1.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/v1.py), [product-workspace.tsx](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/product-workspace.tsx), and [globals.css](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/globals.css). |

---

## 2. Target System Architecture (Public Beta Stack)

```mermaid
flowchart LR
    User["Investor / Fund Team Browser"]
    Vercel["Vercel (Next.js 16 Frontend + BFF Proxy)"]
    Render["Render Free (FastAPI v1 + Bounded Worker + OCR Subprocess)"]
    SupaDB["Supabase Free (PostgreSQL 16 + pgvector + 44+ Forced-RLS Tables)"]
    SupaStore["Supabase Free (Private Storage Bucket: vc-brain-private-decks)"]
    Providers["External Providers (OpenAI, Tavily, Slack, Transactional Email)"]
    GHA["GitHub Actions (CI/CD + Scheduled Encrypted GPG Backups)"]

    User -->|"HTTPS + Session Cookie"| Vercel
    Vercel -->|"Short-lived HS256 Identity JWT"| Render
    Render -->|"Restricted Role (vc_runtime, NOBYPASSRLS)"| SupaDB
    Render -->|"Service Key (Server-Verified Tenant Path)"| SupaStore
    Render -->|"Budget-Reserved Calls & Encrypted Webhooks"| Providers
    GHA -->|"Nightly/Weekly GPG Backup"| SupaDB
    GHA -->|"Nightly/Weekly GPG Backup"| SupaStore
```

> [!WARNING]
> **Free-Tier Guardrails:** Supabase Free caps the database at **500 MB** and Storage at **1 GB**, and pauses after 7 days of inactivity. Render Free sleeps after **15 minutes** of inactivity (~60 s cold start) and shares 750 hours/month. Every phase below enforces strict per-tenant limits, bounded retention for chat/events, and cold-start-tolerant UI states so the app degrades gracefully until Phase 6 upgrades to paid infrastructure.

---

## 3. Sequential Execution Plan

### Phase 0 — Baseline Commit, Full Legacy Purge & Config Alignment

**Goal:** Lock in the current uncommitted work safely, purge 100% of legacy SQLite/Streamlit/mockup/dead code, fix dependency drift, and align deployment configs to Vercel + Render + Supabase.

#### Tasks
1. **Safety Checkpoint Commit**
   - Create a branch (e.g., `chore/v1-baseline`) and commit the current working tree cleanly (excluding untracked local artifacts like `data/demo/vc_brain.db-shm`, `data/demo/vc_brain.db-wal`, `frontend/tsconfig.tsbuildinfo`, `frontend/test-results/`).
   - Update [.gitignore](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/.gitignore) to ignore `*.db-shm`, `*.db-wal`, `frontend/test-results/`, and `frontend/.next-*`.
2. **Full Legacy Purge (Delete)**
   - **Experimental mockup:** `experimental-scale-mockup/` (132 unused C++23/Helm files).
   - **Legacy Streamlit & CLI demos:** `ui/`, [run_demo.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/run_demo.py), [run_scanners.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/run_scanners.py), [app.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/app.py) (if only used by legacy Vercel backend).
   - **Legacy SQLite layer & importer:** [api/routes.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/routes.py), [api/legacy_import.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/legacy_import.py), [memory/store.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/memory/store.py), [memory/signal_store.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/memory/signal_store.py), `memory/vc_brain.db`, `data/demo/`, [scripts/import_legacy_sqlite.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/scripts/import_legacy_sqlite.py), [scripts/smoke_legacy_import.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/scripts/smoke_legacy_import.py), and legacy-only tests (`tests/test_legacy_import.py`, legacy route tests).
   - **Keep active domain modules:** Retain [memory/models.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/memory/models.py), [memory/scoring.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/memory/scoring.py), and [memory/signals.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/memory/signals.py) (optionally rename package `memory/` → `domain/` once imports are updated).
   - **Dead frontend & old deploy configs:** [frontend/app/vc-workspace.tsx](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/vc-workspace.tsx), [frontend/app/api/workspace/route.ts](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/api/workspace/route.ts), `frontend/drizzle/`, [netlify.toml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/netlify.toml), [requirements-vercel.txt](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/requirements-vercel.txt).
   - **Strip legacy middleware from [api/main.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/main.py):** Remove `require_service_token` and `api.routes` mounting so FastAPI serves only `/health`, `/ready`, and `/api/v1/*`.
   - **Note on historical SQL migrations:** Keep existing migrations `0001`–`0034` intact for clean replay, and optionally add a later cleanup migration only if `legacy_imports` / `vc_workspace_states` tables need dropping (do not edit historical migration files in place).
3. **Unify Dependencies & Deployment Configs**
   - Make [requirements.txt](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/requirements.txt) include `-r requirements-api.txt` plus dev/test tools (`pytest`, `ruff`) so CI's `python-backend-tests` runs OCR tests instead of skipping them; remove `streamlit` and `pandas`.
   - Rewrite [vercel.json](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/vercel.json) (or configure Vercel project root directory to `frontend/`) strictly for the Next.js frontend.
   - Update [render.yaml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/render.yaml) to remove `VC_BRAIN_LEGACY_API_ENABLED` and `VC_BRAIN_SERVICE_TOKEN`, tune `VC_BRAIN_DB_POOL_MAX_SIZE=6` (safe for Supabase Free connection limits), and align CORS/origin env vars for Vercel.
   - Update [.github/workflows/ci-cd-release.yml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/.github/workflows/ci-cd-release.yml) to remove `smoke_legacy_import.py` and install `tesseract-ocr` in the Python test job so OCR tests run in CI.

#### Exit Criteria
- `pytest tests/` passes with zero skipped OCR tests and zero references to deleted legacy modules.
- `cd frontend && npm run lint && npm test && npm run api:types:check` passes.
- `scripts/smoke_postgres_isolation.py` passes on disposable Postgres 16.
- Clean git history with zero dead legacy/mockup directories.

---

### Phase 1 — Modular Refactor of Backend & Frontend Monoliths

**Goal:** Break down the two largest maintenance bottlenecks before adding Auth, Subscriptions, Investor Chat, and NL Search.

#### Tasks
1. **Decompose [api/v1.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/v1.py) (3,395 lines)**
   - Create `api/schemas/` for Pydantic request/response models and `api/deps.py` for shared identity, role guards (`require_admin`, `require_member_or_admin`), and DB transaction helpers.
   - Split endpoints into focused routers under `api/routers/`:
     - `organizations.py` (org listing, lifecycle, deletion/restore, members, invitations)
     - `intake.py` (text intake, private file upload, artifact pages & signed downloads)
     - `jobs.py` (job list, status, cursor events, cancel, retry)
     - `companies.py` (company search, semantic search/indexing, dossiers, aliases, pipeline stage)
     - `diligence.py` (notes, IC decisions, tasks, ratings, memo revisions, evaluation exports, decision scenarios)
     - `sourcing.py` (scanners run, sourcing preview, signal review, signal promotion)
     - `monitoring.py` (saved searches, watchlists, tracked metrics & observations)
     - `operations.py` (budgets, operations overview, Slack integration, notification outbox, org exports)
   - Keep `api/v1.py` as a thin router aggregator mounting each sub-router under `/api/v1` (preserving 100% of existing URL paths and OpenAPI operation schemas).
2. **Decompose [frontend/app/product-workspace.tsx](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/product-workspace.tsx) (2,239 lines) & [globals.css](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/globals.css) (1,924 lines)**
   - Extract cohesive workspace views into `frontend/features/`:
     - `frontend/features/workspace/` (shell header, org switcher, cold-start/outage banner, navigation tabs)
     - `frontend/features/intake/` (text/deck intake modal, upload progress, duplicate resolution)
     - `frontend/features/dossier/` (company header, claims/evidence ledger, notes, tasks, IC decisions, memo editor)
     - `frontend/features/sourcing/` (sourcing review queue, promotion modal)
     - `frontend/features/admin/` (members, invitations, org deletion/recovery, archive exports)
   - Move view-specific CSS out of `globals.css` into feature CSS Modules while keeping layered primitive/semantic/component design tokens in `globals.css` (aligned with [docs/design-system.md](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/docs/design-system.md)).
3. **Contract & E2E Verification**
   - Re-run `npm run api:types:check` to confirm zero OpenAPI drift from the router split.

#### Exit Criteria
- No single Python router or React workspace file exceeds ~600 lines.
- All backend tests, `api:types:check`, source-contract tests, and all 71 Playwright E2E workflows pass unchanged.

---

### Phase 2 — Multi-Provider Auth, Self-Serve Onboarding & Dynamic Worker Polling

**Goal:** Enable anyone (solo angel or fund admin) to sign up via Google, Microsoft, or Email/Password/Magic Link, create a workspace in seconds, and have background jobs execute without manual operator CLI intervention.

#### Tasks
1. **Database Migration `0035_auth_identities_and_onboarding.sql`**
   - Add `user_credentials` (email, Argon2id/scrypt password hash, `email_verified_at`, password reset metadata).
   - Add `user_oauth_identities` (`provider` in `('google', 'microsoft')`, `provider_subject`, `user_id`, unique `(provider, provider_subject)`).
   - Add `auth_email_tokens` (SHA-256 token hash, `purpose` in `('magic_link', 'verify_email', 'reset_password')`, short 15-min TTL, single-use `consumed_at`).
   - Enforce strict least-privilege grants so `vc_runtime` accesses auth rows only through tightly scoped queries/functions (never leaking password hashes or token digests in API responses).
2. **Backend Auth & Self-Serve Organization APIs (`api/routers/auth.py` & `organizations.py`)**
   - Endpoints for email registration, password login (constant-time verify + per-IP/email rate limit), magic-link request/verify, email verification, and password reset.
   - Plug in a lightweight transactional email client (`utils/email_client.py` supporting Resend Free / SMTP, with safe console logging in local dev).
   - Add `POST /api/v1/organizations`: authenticated user creates a new workspace (`name`, optional `fund_type`: `solo` | `fund` | `cvc`, optional initial `thesis_summary`). Atomically creates the organization, assigns the creator as active `admin`, provisions default `free` plan entitlements, and emits an audit event. Enforce a per-user org-creation rate limit (e.g., max 3 free orgs per user) to prevent abuse on Supabase Free.
3. **Frontend Auth & Onboarding Flow**
   - Refactor [frontend/app/google-auth.ts](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/frontend/app/google-auth.ts) into `frontend/app/session.ts` managing a unified signed HTTP-only `vc_brain_session` cookie (storing `userId`, `email`, `displayName`, `provider`).
   - Add Next.js auth routes:
     - `frontend/app/api/auth/google/*` (existing, updated to write unified session)
     - `frontend/app/api/auth/microsoft/{start,callback}/route.ts` (PKCE + OIDC ID token verification against Microsoft Entra JWKS)
     - `frontend/app/api/auth/email/{register,login,magic-link,verify,logout}/route.ts`
   - Build a clean Sign-In / Sign-Up screen (Google, Microsoft, Email/Password, Magic Link) and a **First-Run Onboarding Wizard** when `GET /api/v1/organizations` returns `[]` (Step 1: Name your workspace & choose Solo vs. Fund; Step 2: Optional fund thesis; Step 3: Optional teammate email invites → land directly in workspace).
4. **Dynamic Multi-Tenant Worker Polling ([api/worker.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/api/worker.py))**
   - Replace the mandatory static `VC_BRAIN_WORKER_ORGANIZATION_IDS` allowlist with a database query discovering active, non-deletion-pending organizations that currently have queued jobs, due watchlists, pending notifications, or due deletion purges—preserving round-robin fairness rotation across tenants.
   - Keep `VC_BRAIN_WORKER_ORGANIZATION_IDS` as an optional override allowlist and add `VC_BRAIN_WORKER_BLOCKED_ORGANIZATION_IDS` as an emergency kill-switch for noisy/abusive tenants.

#### Exit Criteria
- A brand-new user can sign up via Email/Magic Link, Google, or Microsoft, create an organization in the UI, invite a teammate, and run a background job without touching any CLI script or env var.
- Cross-tenant RLS smoke test (`scripts/smoke_postgres_isolation.py`) updated and passing for migration `0035` + self-serve orgs.
- Playwright E2E covers sign-up, onboarding wizard, and multi-org switching.

---

### Phase 3 — Subscription Tiers, Entitlements & Subscription UI (No Payment Gateway Yet)

**Goal:** Establish the full Tiered PLG plan model, connect quotas directly to the existing PostgreSQL budget/storage guardrails, and ship a polished **Subscription & Plan** section in the app—payment-gateway-ready for Stripe later, with zero live billing yet.

#### Tasks
1. **Database Migration `0036_subscription_plans.sql`**
   - Create `subscription_plans` reference table seeded with 4 tiers:
     - **Free (Solo / Explorer):** 1 seat, conservative monthly AI budget cap (e.g., \$2/mo), 25 MB private deck storage, lexical search + limited evaluations/month.
     - **Pro (Solo Investor):** 1 seat, higher monthly AI budget cap, 250 MB storage, semantic search + Investor Chat + NL Search + watchlists.
     - **Team (Seed / Boutique Fund):** Up to 10 seats, shared fund AI cap, 1 GB storage (or paid-infra quota), Slack alerts, Decision Lab shared scenarios, memo revisions, PDF/MD packages.
     - **Enterprise (Institutional / CVC):** Unlimited seats, custom caps, org ZIP archive exports, SSO/SAML & dedicated infra (marked *Coming Soon / Contact Sales*).
   - Create `organization_subscriptions` table (forced RLS): `organization_id`, `plan_code`, `status` (`active`, `trialing`, `waitlist_upgrade`), `seat_limit`, `monthly_ai_cap_usd`, `daily_ai_cap_usd`, `storage_cap_bytes`, `feature_flags` (JSONB), plus future Stripe placeholder columns (`billing_provider`, `external_customer_id`, `external_subscription_id` — nullable, unused for now).
   - Create `subscription_upgrade_requests` table (forced RLS) to capture user upgrade interest / requested tier + optional notes until payments launch.
2. **Entitlement Enforcement (`api/routers/subscriptions.py` + Guards)**
   - Wire `organization_subscriptions` caps directly into organization budget/storage enforcement so free-tier signups automatically get safe, bounded defaults without risking runaway OpenAI/Supabase Free costs.
   - Enforce `seat_limit` on `POST /api/v1/invitations` and feature-flag checks where appropriate (returning clear `402`/`403` JSON error codes with `required_plan` metadata so the UI shows an inline upgrade prompt rather than a generic failure).
   - Endpoints:
     - `GET /api/v1/subscription` (current tier, feature entitlements, live usage vs. limits: active seats, MTD AI spend, tracked storage bytes, evaluations run this month)
     - `GET /api/v1/subscription/plans` (public/authenticated catalog of plans)
     - `POST /api/v1/subscription/upgrade-request` (admin submits upgrade intent for Pro/Team/Enterprise; stored in Postgres + optional operator notification; returns clear confirmation with no payment collected)
3. **Frontend Subscription Section (`frontend/features/billing/subscription-panel.tsx`)**
   - Add a dedicated **Subscription & Usage** section accessible from workspace navigation/settings (readable by all roles; upgrade requests & cap tuning restricted to `admin`).
   - Display:
     - Current plan summary card + real-time usage progress bars (Seats, Monthly AI Budget, Deck Storage).
     - Interactive 4-tier comparison grid (**Free / Pro / Team / Enterprise**) matching the warm ivory / graphite / electric lime design system.
     - Clear **"Payments launching soon — Request Early Upgrade"** modal flow (submits to `/api/v1/subscription/upgrade-request`) and a clean disabled/placeholder Billing History card noting invoices will appear once billing goes live.

#### Exit Criteria
- Newly created organizations automatically receive the `free` plan with strict spend, seat, and storage caps enforced in PostgreSQL.
- Subscription UI renders accurately in light/dark themes and comfortable/compact densities, passes Playwright E2E (admin vs. viewer permissions, upgrade request flow, seat-limit error UX), and requires zero Stripe credentials.

---

### Phase 4 — Tenant-Scoped Investor Chat & Natural-Language Query Agent

**Goal:** Bring the two remaining high-value AI agents into the v1 multi-tenant architecture with strict grounding, RLS persistence, and atomic cost controls.

#### Tasks
1. **Database Migration `0037_investor_chat.sql`**
   - Add `company_chat_threads` (`id`, `organization_id`, `company_id`, `created_by`, `title`, `created_at`, `updated_at`) and `company_chat_messages` (`id`, `organization_id`, `thread_id`, `role` in `('user', 'assistant')`, `author_user_id`, `content`, `reasoning_steps_json`, `cited_evidence_ids`, `provider_usage_id`, `created_at`) with **forced RLS** and tenant-scoped indexes.
   - Add a bounded message cap per thread / per company (e.g., max 100 messages per company or auto-summary truncation) to keep Supabase Free database footprint predictable.
2. **Upgrade [agents/investor_chat_agent.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/agents/investor_chat_agent.py) & [agents/query_agent.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/agents/query_agent.py)**
   - Add strict Pydantic response contracts to [agents/contracts.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/agents/contracts.py):
     - `InvestorChatResponse` (visible reasoning passes + grounded final answer + `cited_evidence_ids`, refusing to invent claims or give yes/no investment verdicts)
     - `StructuredSearchFiltersResponse` (`sector`, `geography`, `stage`, `pipeline_stage`, `has_verified_claims`, `min_conviction`, `keywords`)
   - Remove implicit stub fallbacks in production mode; wire both agents through the shared provider usage tracker (`utils/provider_usage.py`) and atomic platform + organization budget reservation/settlement.
   - Translate `StructuredSearchFiltersResponse` into parameterized PostgreSQL `WHERE` clauses inside tenant-scoped RLS transactions (reusing existing company search indexes), falling back cleanly to lexical search with a visible status badge when AI parsing is unavailable or unacknowledged.
3. **API Endpoints (`api/routers/companies.py`)**
   - `GET /api/v1/companies/{company_id}/chat` (list org-visible chat messages for the dossier; readable by `admin`, `member`, `viewer`).
   - `POST /api/v1/companies/{company_id}/chat` (`admin`/`member` only; requires `Idempotency-Key` and `external_processing_acknowledged: true`; reserves budget, runs grounded multi-pass reasoning over the dossier's persisted evaluation/claims/evidence/adversarial view, persists turn + usage atomically).
   - `POST /api/v1/companies/nl-search` (all active org roles; parses natural-language query when `use_ai_filters=true` + `external_processing_acknowledged=true`, returns parsed filter chips + matching tenant companies + explicit fallback status).
4. **Frontend UI**
   - **Investor Chat panel** (`frontend/features/diligence/investor-chat.tsx`) inside the Company Dossier: displays org-shared thread history, collapsible multi-pass reasoning steps ("Evidence Digest → Bull Take → Bear Take → Grounded Summary"), clickable citations back to claims/deck pages, explicit external-processing checkbox, and read-only view for `viewer`s.
   - **Natural-Language Query bar** integrated into the Discovery search surface: displays parsed structured filter chips that users can remove/tweak, with honest lexical-fallback indicators when AI parsing is off or budget-capped.

#### Exit Criteria
- Cross-tenant RLS smoke test verifies zero leakage of `company_chat_threads` / `company_chat_messages`.
- Backend tests verify grounded refusal, budget reservation/settlement, viewer write denial, and NL-to-SQL filter accuracy + lexical fallback.
- Playwright E2E exercises Investor Chat (member send + viewer read-only) and NL Search filter chip rendering/fallback.

---

### Phase 5 — Free-Tier Production Deployment & Fast Public Beta Launch Gate

**Goal:** Deploy the clean v1 SaaS to **Vercel + Render Free + Supabase Free**, harden free-tier operational UX, and pass every live end-to-end verification check.

#### Tasks
1. **Provision Live Infrastructure**
   - **Supabase Free (Frankfurt):** Create project, create dedicated `vc_runtime` (`NOSUPERUSER NOBYPASSRLS`) role, run `scripts/migrate_postgres.py` (`0001`–`0037`), create private Storage bucket `vc-brain-private-decks` (10 MB file limit).
   - **Render Free:** Connect repo using [render.yaml](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/render.yaml) (Docker runtime from [docker/api.Dockerfile](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/docker/api.Dockerfile)), enable `VC_BRAIN_RUN_BOUNDED_WORKER=true`, configure secrets (`VC_BRAIN_DATABASE_URL`, `VC_BRAIN_INTERNAL_JWT_SECRET`, `VC_BRAIN_SUPABASE_URL`, `VC_BRAIN_SUPABASE_SERVICE_KEY`, `VC_BRAIN_WEBHOOK_ENCRYPTION_KEY`, `OPENAI_API_KEY`, `TAVILY_API_KEY`, provider unit prices, conservative platform spend cap & `VC_BRAIN_STORAGE_MAX_BYTES=750000000` leaving headroom under Supabase's 1 GB limit).
   - **Vercel:** Connect `frontend/` root, set `VC_BRAIN_BACKEND_URL` (Render URL), matching `VC_BRAIN_INTERNAL_JWT_SECRET`, `AUTH_SECRET`, Google & Microsoft OAuth credentials, and transactional email key.
2. **Free-Tier Resilience & Automated Backups**
   - Add a **Cold-Start Wake-Up State** in the frontend proxy/UI: if Render returns a timeout/502/503 while waking from 15-min sleep, show a friendly *"Waking up workspace engine (~30–60 s)..."* progress banner with automatic backoff retry instead of a raw error screen.
   - Add a **GitHub Actions Scheduled Operations Workflow** (`.github/workflows/free-tier-ops.yml`):
     - Periodic health ping (optional, mindful of Render's 750 hrs/month limit — only ping DB lightly once every few days to prevent Supabase 7-day auto-pause, while letting Render sleep when idle).
     - Automated weekly GPG-encrypted backup running [scripts/backup_postgres.sh](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/scripts/backup_postgres.sh) and [scripts/backup_private_storage.py](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/scripts/backup_private_storage.py) stored outside Supabase.
3. **Execute the Fast Public Beta Launch Gate Checklist**
   - [ ] **Live Auth & Onboarding:** Create 2 separate orgs via self-serve signup (Google + Email Magic Link), confirm strict tenant isolation against live Supabase.
   - [ ] **Live Private Storage & Deck Pipeline:** Upload a real multi-page PDF pitch deck (text + image pages) → verify Supabase Storage upload, OCR + 5-page visual extraction, 5-minute signed download URL, and atomic storage quota accounting.
   - [ ] **Live AI & Search End-to-End:** Run one full live evaluation (OpenAI + Tavily), one Investor Chat conversation, one NL Search, and one optional Semantic Search; verify settled spend matches provider dashboards.
   - [ ] **Live Slack Delivery:** Configure a real Slack workspace webhook in an org, trigger a watchlist/metric alert, confirm minimal-metadata message delivery + simulated failure retry.
   - [ ] **Basic Backup & Restore Drill:** Run encrypted Postgres + private storage backup against live Supabase and restore Postgres into a fresh local/disposable DB verifying row counts and RLS.
   - [ ] **Full CI Green:** All 5 GitHub Actions jobs pass on `main` (pytest + OCR, Postgres RLS smoke, OpenAPI type check, Next.js build + Playwright E2E, Docker + SBOM on tag).

#### Exit Criteria
- All 6 Fast Public Beta Launch Gate items checked off with recorded evidence in an updated [docs/INDUSTRY_READINESS_REPORT.md](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/docs/INDUSTRY_READINESS_REPORT.md).
- Public URL live and ready for invited/public beta users.

---

### Phase 6 — Post-Launch Roadmap to Full Commercial GA (Paid Scale & Compliance)

Once Public Beta validates demand and workflows, execute these four tracks to reach full SLA-backed Commercial GA:

1. **Track A — Live Billing (Stripe Integration)**
   - Connect Stripe Checkout, Customer Portal, and signed Webhooks (`customer.subscription.created/updated/deleted`, `invoice.payment_failed`) directly to the Phase 3 `organization_subscriptions` table.
   - Turn the Subscription UI's *"Request Early Upgrade"* buttons into instant self-serve plan upgrades and add optional AI credit top-up packs.
2. **Track B — Paid SLA Infrastructure Migration**
   - Upgrade Supabase Free → **Supabase Pro** (daily auto-backups + PITR, 8 GB+ DB, 100 GB storage, no pausing).
   - Upgrade Render Free → **Render Paid Web Service + Dedicated Background Worker Service** (zero cold starts, horizontal worker scaling, cross-process fairness verification).
   - Move PDF/OCR subprocess parsing (`api/pdf_extract_worker.py`, `api/pdf_render_worker.py`) into a **separate network-isolated container/sandbox** with no DB or provider credentials.
3. **Track C — Evidence Quality & Hosted Benchmarks**
   - Assemble the held-out 50+ independently annotated deck dataset, freeze predictions, pass `vc-evidence-release-v1` thresholds (0% unsupported citations, ≥95% verified precision, ≥80% contradiction recall), and record SHA-256 approval via [docs/evidence-benchmark-release.md](file:///home/arachknight/Documents/Projects/Personal/The_VC_Brain/docs/evidence-benchmark-release.md).
   - Run hosted search, cold-start, and full evaluation workload benchmarks against paid infrastructure.
4. **Track D — Enterprise Compliance & Expansion**
   - Publish Terms of Service, Privacy Policy, AI Subprocessor Disclosure, and DPA; complete SOC 2 Type I/II readiness controls.
   - Add Enterprise SAML 2.0 / OIDC SSO + SCIM provisioning, CRM integrations (Affinity/HubSpot), and automated deck/update metric extraction.

---

## 4. Suggested Working Rhythm (Solo Builder)

| Phase | Core Deliverable | Recommended Git Milestone |
|---|---|---|
| **Phase 0** | Pure v1 codebase, unified deps, Vercel/Render configs | Tag `v0.1.0-clean-v1` |
| **Phase 1** | Modular `api/routers/*` & `frontend/features/*` | Tag `v0.2.0-modular` |
| **Phase 2** | Google/Microsoft/Email Auth + Self-Serve Onboarding + Dynamic Worker | Tag `v0.3.0-self-serve` |
| **Phase 3** | Subscription Tiers, Quotas & Subscription UI (No Payment) | Tag `v0.4.0-subscriptions-ui` |
| **Phase 4** | Tenant-Scoped Investor Chat + NL Query Agent | Tag `v0.5.0-ai-workspace` |
| **Phase 5** | Live Vercel/Render/Supabase Deploy + Beta Gate Passed | Tag `v1.0.0-beta.1` |
| **Phase 6** | Stripe + Paid Infra + Isolated PDF Sandbox + 50-Deck Benchmark | Tag `v1.0.0` (Commercial GA) |
