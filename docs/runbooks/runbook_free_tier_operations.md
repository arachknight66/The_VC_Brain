# Free-Tier Deployment & Operations Runbook (Vercel + Render Free + Supabase Free)

This runbook governs the **Fast Public Beta** deployment stack: **Vercel Hobby (Next.js 16 frontend)** + **Render Free (FastAPI `/api/v1` + bounded worker Docker container)** + **Supabase Free (PostgreSQL 16 + `pgvector` + private Storage bucket)**.

> [!WARNING]
> Free tiers have no uptime, recovery-time, or recovery-point SLA. Do not advertise enterprise availability guarantees until upgraded to paid infrastructure (see Phase 6 of [FINAL_PRODUCT_PLAN.md](../FINAL_PRODUCT_PLAN.md)).

## 1. Free-Tier Operating Limits & Mitigations

| Provider | Free Limit | Built-In Mitigation |
|---|---|---|
| **Vercel Hobby** | Serverless function timeout & hobby bandwidth limits | Next.js acts purely as a thin auth + JWT-signing BFF proxy (`frontend/`). No direct PostgreSQL connections from Next.js. |
| **Render Free** | Spins down after 15 min idle (~30–60 s cold start); ephemeral disk; 750 free hours/month | Durable PostgreSQL job queue (`vc_jobs`) preserves checkpoints across restarts; frontend displays an automatic cold-start wake-up banner (`service_waking_up`) with backoff retry; DB pool capped at `1/6`. |
| **Supabase Free** | 500 MB database, 1 GB Storage, 5 GB egress, pauses after 7 days inactivity, no PITR/auto-backups | Strict 10 MB / 50-page intake limit, 100-message chat retention cap per dossier, `VC_BRAIN_STORAGE_MAX_BYTES=750000000` platform ceiling, and `.github/workflows/free-tier-ops.yml` (3-day DB keep-alive + weekly GPG-encrypted DB & private-storage backups). |

## 2. Step-by-Step Provisioning

### A. Supabase Free (Frankfurt / `eu-central-1`)
1. Create a new Supabase project in **Frankfurt (`eu-central-1`)** with `pgvector` enabled.
2. Create a **private** Storage bucket named `vc-brain-private-decks` with a 10 MB file size limit.
3. In the SQL editor (as migration owner), create a dedicated restricted runtime role:
   ```sql
   CREATE ROLE vc_runtime LOGIN PASSWORD '<strong-runtime-password>' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
   ```
4. Apply all migrations (`0001`–`0037`) from your workstation:
   ```bash
   export VC_BRAIN_MIGRATION_DATABASE_URL='postgresql://postgres:<admin-pw>@db.<project>.supabase.co:5432/postgres?sslmode=require'
   export VC_BRAIN_RUNTIME_DB_ROLE='vc_runtime'
   python scripts/migrate_postgres.py
   ```
5. Configure conservative platform spend caps (stays disabled until `--enable` is passed):
   ```bash
   export VC_BRAIN_BUDGET_DATABASE_URL="$VC_BRAIN_MIGRATION_DATABASE_URL"
   python scripts/configure_platform_budget.py --daily-usd 5 --monthly-usd 25 --enable
   ```

### B. Render Free (Backend API + Bounded Worker)
1. Connect the repository using [render.yaml](../../render.yaml) (Docker runtime from `docker/api.Dockerfile`, region `frankfurt`, health check `/health`).
2. Set required secrets in Render:
   - `VC_BRAIN_DATABASE_URL`: `postgresql://vc_runtime:<runtime-pw>@db.<project>.supabase.co:5432/postgres?sslmode=require`
   - `VC_BRAIN_INTERNAL_JWT_SECRET`: 32+ byte random secret (must match Vercel)
   - `VC_BRAIN_ALLOWED_ORIGINS`: `https://<your-app>.vercel.app`
   - `VC_BRAIN_WEB_BASE_URL`: `https://<your-app>.vercel.app`
   - `VC_BRAIN_SUPABASE_URL` & `VC_BRAIN_SUPABASE_SERVICE_KEY` (server-only, never expose to Vercel/browser)
   - `VC_BRAIN_STORAGE_MAX_BYTES`: `750000000` (leaves headroom under Supabase's 1 GB limit)
   - `VC_BRAIN_WEBHOOK_ENCRYPTION_KEY`: Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`)
   - `VC_BRAIN_RUN_BOUNDED_WORKER`: `true` (leave `VC_BRAIN_WORKER_ORGANIZATION_IDS` blank for dynamic multi-tenant discovery)
   - `GEMINI_API_KEY` (or `OPENAI_API_KEY`; Gemini wins when both are set) and `TAVILY_API_KEY`. The Gemini key must belong to a project with billing on. On the free tier Google may use the decks to improve its products and human reviewers may read them, and its terms allow only the paid tier for users in the EEA, Switzerland and the UK
   - `VC_BRAIN_EVALUATION_RESERVATION_USD`=`0.25`, `VC_BRAIN_TAVILY_USD_PER_SEARCH`=`0.008`, and the price of the provider in use, checked 2026-12-31: `VC_BRAIN_GEMINI_INPUT_USD_PER_1M`=`0.30` and `VC_BRAIN_GEMINI_OUTPUT_USD_PER_1M`=`2.50` for the default `gemini-3.5-flash-lite`, or `VC_BRAIN_OPENAI_INPUT_USD_PER_1M`=`0.10` and `VC_BRAIN_OPENAI_OUTPUT_USD_PER_1M`=`0.50` for `gpt-6-luna`. Change them together with `GEMINI_MODEL` or `OPENAI_MODEL`
   - `RESEND_API_KEY` & `VC_BRAIN_EMAIL_FROM`: required for every sign-in method except Google. Email sign-up, magic links and the first Microsoft sign-in all wait for a link sent to the mailbox; without these values they return an "email is not configured" message.

### C. Vercel (Next.js Frontend)
1. Import the repository into Vercel (uses [vercel.json](../../vercel.json) targeting `frontend/`).
2. Set required environment variables in Vercel:
   - `VC_BRAIN_BACKEND_URL`: `https://<your-service>.onrender.com`
   - `VC_BRAIN_INTERNAL_JWT_SECRET`: exact match with Render
   - `AUTH_SECRET`: 32+ byte random secret
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_ALLOW_ANY_ACCOUNT=true`
   - Optional: `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_TENANT_ID=common` (set a tenant GUID to accept only that organization)

### D. GitHub Actions Operations Secrets
Add these repository secrets so `.github/workflows/free-tier-ops.yml` keeps Supabase awake and produces weekly encrypted GPG backups:
- `VC_BRAIN_DATABASE_URL` (restricted runtime connection for keep-alive `SELECT 1`)
- `VC_BRAIN_BACKUP_DATABASE_URL` (privileged backup connection)
- `VC_BRAIN_BACKUP_GPG_PUBLIC_KEY` (ASCII-armored public key) & `VC_BRAIN_BACKUP_GPG_RECIPIENT`
- `VC_BRAIN_SUPABASE_URL` & `VC_BRAIN_SUPABASE_SERVICE_KEY`

## 3. Fast Public Beta Launch Gate Checklist

Complete all six checks against the live Vercel + Render + Supabase deployment before sharing the URL publicly:

- [ ] **1. Live Auth & Multi-Tenant Isolation**: Sign up two separate accounts (Google + Email/Magic Link), create two self-serve workspaces via the onboarding wizard, and confirm zero cross-tenant visibility.
- [ ] **2. Live Private Deck Pipeline**: Upload a multi-page PDF pitch deck (text + image page) → verify private Supabase upload, OCR/visual page extraction, 5-minute signed download link, and storage quota accounting.
- [ ] **3. Live AI & Search End-to-End**: Run one full evaluation (Gemini + Tavily), one Investor Chat question, one Natural-Language Search, and one Semantic Search; verify settled spend matches provider dashboards.
- [ ] **4. Live Slack Alert Delivery**: Configure a real Slack incoming webhook in an org, trigger a watchlist/metric alert, confirm minimal-metadata message delivery, and verify retry recovery.
- [ ] **5. Encrypted Backup & Restore Drill**: Trigger `.github/workflows/free-tier-ops.yml`, download the encrypted `.dump.gpg` archive, decrypt locally, and restore into a fresh disposable PostgreSQL 16 database verifying row counts and RLS.
- [ ] **6. Full CI Green**: All GitHub Actions CI checks pass on `main` (Python pytest + OCR, PostgreSQL 16 forced-RLS smoke, OpenAPI drift check, ESLint + Next.js build + full Playwright E2E suite).
