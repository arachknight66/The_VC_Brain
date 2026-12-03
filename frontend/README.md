# VC Brain web application

This Next.js 16 / React 19 application contains the expressive, accessible investor workspace and the Google sign-in flow. The design foundation uses warm ivory and graphite surfaces with electric lime for focus and primary actions. Interface state is intended to remain legible in light and dark themes, and the workspace already includes responsive navigation, reduced-motion handling, explicit organization selection, and recovery messaging.

## Authentication and tenancy

- Google sign-in authenticates the person; it does not grant organization membership.
- `/api/organizations` forwards a short-lived signed identity assertion to FastAPI, which lists active memberships and resolves the selected organization and current role from PostgreSQL.
- `/api/vc/api/v1/*` is a same-origin server-side proxy. It signs the authenticated Google identity and selected organization; FastAPI rechecks current membership and derives the current role on every request.
- The invitation acceptance route is the sole membership exception: it requires a signed-in Google identity, the target organization, and a valid one-time invitation token bound to that email.
- Every signed-in environment uses the API-backed workspace and the same versioned tenant-scoped services. The retired `/api/workspace` route returns `410` in every environment; Next.js no longer reads or writes organization data directly in PostgreSQL.
- FastAPI's non-versioned legacy endpoints default to disabled and require `VC_BRAIN_LEGACY_API_ENABLED=true` plus a configured `VC_BRAIN_SERVICE_TOKEN` when a local CLI or Streamlit compatibility client needs them.

## Environment

Set these in `frontend/.env.local`:

| Variable | Purpose |
| --- | --- |
| `VC_BRAIN_BACKEND_URL` | FastAPI origin; defaults to `http://127.0.0.1:8000` in development. |
| `VC_BRAIN_INTERNAL_JWT_SECRET` | Shared server-only HMAC key, at least 32 bytes, matching the API. |
| `AUTH_SECRET` | Google session and OAuth state signing secret, at least 32 characters outside development. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google OAuth client settings. |
| `GOOGLE_ALLOWED_EMAILS` | Optional sign-in allowlist. It does not create memberships. |
| `GOOGLE_WORKSPACE_DOMAIN` | Optional sign-in restriction. It does not create memberships. |
| `VC_BRAIN_WEB_BASE_URL` | Configure on the API to produce absolute invitation URLs. |

The API owns PostgreSQL access and needs the schema from `migrations/postgres/0001_product_core.sql` plus an operator-created first organization. The web container needs only API URL, identity-signing secret, and Google session/OAuth settings. See the root [setup guide](../README.md).

## Commands

```bash
npm ci
npm run dev
npm run build
npm run lint
npm test
```

The app has a production build and source-level UI contract checks. See the root readiness report for current release gates and measured coverage.

## Current API-backed capability

The API-backed workspace calls the versioned API for organization selection, tenant-scoped company search and dossiers, invitation links, idempotent intake, job status, retry, and cancellation. Search uses polling and cursor pagination. A bounded PostgreSQL worker can be enabled as a separate process or beside FastAPI; configure an explicit organization allowlist and provider budgets as described in the root setup guide.

Organization admins can configure per-fund spend limits in the workspace through the versioned budgets API. The global platform cap is operator-managed separately, and both layers default to disabled. Intake explains that the founder, company, and deck text may be sent to configured AI and indexed-search providers and requires acknowledgment before submission. No implementation enables spend automatically.
