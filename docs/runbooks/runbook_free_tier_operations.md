# Free-tier deployment operating limits

**Checked:** 17 November 2026 against the providers' official documentation. Recheck these limits before each pilot because provider plans can change and older accounts may remain on legacy terms.

The Netlify Free + Render Free + Supabase Free topology is for preview and invited, non-confidential pilots only. It has no uptime, recovery-time, or recovery-point promise. Do not publish that the benchmark targets are supported by these plans. The plan's targets (25 funds, 250 users, 500,000 companies, 1,000 evaluations per day) are workload benchmarks, not provider capacity commitments.

## Current limits that affect this application

| Provider | Current documented Free limit | Product impact |
| --- | --- | --- |
| Netlify | New credit-based Free teams receive 300 credits per month with a hard limit and no auto-recharge. Production deployments consume 15 credits. Web requests and bandwidth also consume credits; when exhausted, sites pause. | The Next.js site and server routes can become unavailable before the month ends. Track the team credit balance and publish only necessary production changes. |
| Render | Free web services spin down after 15 minutes without inbound traffic and take about a minute to start again. The filesystem is ephemeral. Each workspace receives 750 free instance hours per month; exhausting the allowance suspends Free web services. | The API may have a cold-start delay; temporary uploads or local database files must never be treated as durable. Durable work belongs in PostgreSQL before the request returns. |
| Render Postgres | Free databases are 1 GB, expire after 30 days, and have no backups. | Do not use Render Free Postgres for product data. The chosen topology uses Supabase PostgreSQL instead. |
| Supabase | Free includes 500 MB database, 1 GB Storage, 5 GB egress, 50 MB maximum upload, and project pausing after a week of low database activity. Automatic backups and point-in-time recovery are not included. | The app's stricter 10 MB / 50 page intake limit stays in force. Reserve storage and egress at the application level, run encrypted backups outside the project, and expect the database/API/storage project to pause. |

Sources: [Netlify credit-based plan limits](https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/credit-based-pricing-plans/), [Netlify credit usage and paused projects](https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/billing-faq-for-credit-based-plans/), [Render Free limits](https://render.com/docs/free), [Supabase pricing and quotas](https://supabase.com/pricing), [Supabase Free project pausing](https://supabase.com/docs/guides/platform/free-project-pausing).

Render explicitly says Free instances are not for production applications. Treat this topology as a preview or tightly scoped, non-confidential pilot only. Free Render services also consume shared outbound-bandwidth allowances: exhaustion can incur supplementary charges when billing permits them, or suspend services when no payment method is configured. Check the workspace usage and spend-limit settings before exposing the API to real users.

## Before inviting a pilot organization

1. Confirm each provider account's plan type and current included quota. Netlify accounts created before 4 September 2025 may still use legacy terms; review the actual account's billing page rather than assuming the credit-based limits apply.
2. Select Frankfurt for Supabase database and private object storage. Verify the actual project region and record any provider processing locations separately in the intake disclosure.
3. Keep provider spending disabled until platform and organization caps, provider unit prices, object reservations, and the worker organization allowlist have been reviewed.
4. Keep automatic recharge/top-ups disabled. Do not attach or authorize a payment method as a deployment side effect. If the operator intentionally moves to a paid tier later, review and approve that change separately.
5. Exercise the encrypted database backup and private-object backup against the intended external destination; restore both into isolated targets and check that record references and object checksums agree before accepting confidential data.
6. Verify that organization-scoped uploads remain within the operator's conservative storage ceiling, which must be set below the provider quota to leave room for exports, derived pages, and operational overhead.
7. Send a test notification to an organization-controlled Slack workspace, then verify delivery, failure visibility, retry, and the minimum-metadata payload.
8. Verify the user-facing cold-start, pause, timeout, and reconnect states while a durable job is queued or running. A sleeping service can delay the job; it must not erase its checkpoints.

## Routine operator checks

- Review provider usage and remaining quota weekly during an invited pilot and before every release. Netlify credit exhaustion can pause all sites on the team. Render's included outbound bandwidth is shared at workspace level; exhaustion can trigger supplementary charges or service suspension depending on billing configuration. Keep product-level provider caps separate from hosting spend limits.
- Review Supabase database, Storage, and egress usage. Keep application thresholds below the provider limits and pause new ingestion before a quota breach; existing authorized research should remain readable whenever the service is reachable.
- Check API readiness and the oldest queued job after a cold start. Confirm that scheduled watchlist scans remain due in PostgreSQL and that a delayed worker resumes them.
- Produce fresh encrypted database and private-object archives on an operator-owned schedule. Free provider plans do not supply the paired backup-and-restore guarantee required for confidential pilot data.
- Re-run the isolated restore exercise after schema changes, storage adapter changes, or changes to retention/deletion logic.

The repository's local benchmarks do not measure these hosted quotas, cold-start time, external bandwidth billing, live object-store behavior, or combined API/worker capacity. Report those as unmeasured until exercised on the actual provider accounts.
