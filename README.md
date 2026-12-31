# VC Brain

VC Brain is an evidence-grounded venture intelligence SaaS workspace for startup sourcing, monitoring, and diligence. Built for both solo investors and multi-person fund teams, it pairs restrained, readable research surfaces with an electric lime accent, multi-tenant PostgreSQL Row-Level Security, and citation-verified AI diligence workflows.

See [docs/FINAL_PRODUCT_PLAN.md](docs/FINAL_PRODUCT_PLAN.md) for the complete roadmap and [docs/runbooks/runbook_free_tier_operations.md](docs/runbooks/runbook_free_tier_operations.md) for the Vercel + Render Free + Supabase Free deployment and Fast Public Beta launch gate checklist.

## Key Capabilities

- **Multi-Provider Auth & Self-Serve Onboarding**: Sign in with Google OAuth, Microsoft Entra ID OAuth, Email + Password (`scrypt`), or single-use Magic Sign-In Links. First-time users create a tenant-isolated workspace (Solo Investor, VC Fund, or Corporate VC) in seconds or accept email-matched team invitations.
- **Strict Multi-Tenant PostgreSQL + Forced RLS**: 37 incremental PostgreSQL 16 + `pgvector` migrations (`migrations/postgres/0001`–`0037`) run under a dedicated non-superuser, non-`BYPASSRLS` runtime role (`vc_runtime`).
- **Evidence-Grounded Multi-Agent Diligence**: Strict Pydantic contracts ([agents/contracts.py](agents/contracts.py)), lexical claim/contradiction verification, bounded subprocess PDF/OCR (up to 10 image pages) and 5-page visual analysis, plus atomic two-layer (platform + organization) USD spend and storage caps.
- **Investor Chat & Natural-Language Discovery**: Persistent, organization-shared per-dossier Investor Chat citing only persisted evidence IDs, plus Natural-Language compound filter search (`GET /api/v1/companies/nl-search`) and optional pgvector Semantic Search with honest lexical fallback.
- **Fund Collaboration & Monitoring**: Shared notes, append-only IC decisions, versioned diligence tasks & partner memo revisions with conflict recovery, conviction ratings, Decision Lab shared scenarios, tracked metrics with threshold alerts, daily watchlists, encrypted Slack webhook delivery, and Markdown/PDF/ZIP exports.
- **Free Demo With One Allowance**: No paid tier and no payment code. Every workspace gets the same limits (5 seats, 10 evaluations and 2 USD of AI a month, 25 MB of decks), kept in the `free` row of `vc_subscription_plans` and enforced in PostgreSQL.
- **Dynamic Multi-Tenant Worker**: PostgreSQL-backed durable job queue (`api/worker.py`) with leases, fencing tokens, stage checkpoints, and automatic active-organization discovery (with optional allowlist/denylist overrides).

## Architecture Map

- `agents/`: Multi-agent evaluation pipeline (`agents/pipeline.py`), strict output contracts (`agents/contracts.py`), Investor Chat (`agents/investor_chat_agent.py`), and NL Query parsing (`agents/query_agent.py`).
- `api/`: FastAPI `/api/v1` app (`api/main.py`, `api/v1.py`, `api/deps.py`, `api/schemas/v1.py`), 11 focused domain routers under `api/routers/`, durable PostgreSQL workers (`api/worker.py`, `api/jobs.py`), private storage, and bounded PDF/OCR subprocess workers.
- `migrations/postgres/`: Incremental PostgreSQL 16 + `pgvector` schema (`0001`–`0037`) with forced RLS.
- `frontend/`: Next.js 16 / React 19 / Tailwind CSS 4 web app, authenticated BFF proxy (`frontend/app/api/vc/[...path]/route.ts`), multi-provider auth routes, auto-generated OpenAPI TypeScript contracts (`frontend/types/api.generated.ts`), modular feature UIs under `frontend/features/`, and Playwright E2E suite (`frontend/e2e/`).
- `scanners/`: Public signal scanners (GitHub, arXiv, accelerators, indexed web).
- `scripts/`: Schema migrator (`scripts/migrate_postgres.py`), org bootstrap, budget setup, GPG-encrypted DB/storage backup & restore, RLS isolation smoke, and capacity benchmarks.
- `docs/`: [FINAL_PRODUCT_PLAN.md](docs/FINAL_PRODUCT_PLAN.md), [INDUSTRY_READINESS_REPORT.md](docs/INDUSTRY_READINESS_REPORT.md), [design-system.md](docs/design-system.md), and operational runbooks.

## Local Development

### 1. Docker Compose Stack (Recommended)

```bash
cp .env.example .env
docker compose up --build -d postgres
docker compose --profile tools run --rm migrate
docker compose up --build -d api web
```

Optional standalone worker profile:

```bash
docker compose --profile worker up --build -d worker
```

Open `http://localhost:3000`. FastAPI liveness is at `http://localhost:8000/health` and PostgreSQL/schema readiness is at `http://localhost:8000/ready`.

### 2. Running Directly Without Docker

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Apply PostgreSQL 16 migrations with a separate migration-owner role:
export VC_BRAIN_MIGRATION_DATABASE_URL='postgresql://migration-owner:...@localhost/vc_brain'
export VC_BRAIN_RUNTIME_DB_ROLE='vc_runtime'
python scripts/migrate_postgres.py

# Start FastAPI (/api/v1):
uvicorn api.main:app --reload --port 8000

# In a second terminal, start Next.js:
cd frontend
npm ci
npm run dev
```

### 3. Running Tests & Contract Checks

```bash
# Backend tests (including OCR intake tests)
pytest tests/ -q

# Frontend OpenAPI drift check, source contracts, lint, build, and Playwright E2E
cd frontend
npm run api:types:check
node --test tests/source-contracts.test.mjs
npm run lint
npm run build
npm run test:e2e
```

## Production Free-Tier Topology

VC Brain targets **Vercel (Next.js frontend)** + **Render Free (FastAPI + bounded worker Docker container)** + **Supabase Free (PostgreSQL 16 + `pgvector` + private Storage)** for its Fast Public Beta, backed by `.github/workflows/free-tier-ops.yml` for 3-day DB keep-alive and weekly GPG-encrypted DB/object backups. Follow [docs/runbooks/runbook_free_tier_operations.md](docs/runbooks/runbook_free_tier_operations.md) for provisioning and launch-gate verification.
