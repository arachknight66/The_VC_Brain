# API company search capacity benchmark

The benchmark sends read-only `GET /api/v1/companies/search` requests and prints
JSON containing p50/p95/p99 latency, throughput, status counts, and errors. It
does not seed or modify data. Preload the benchmark dataset before running;
the operator target is 500,000 companies in the selected organization.

Set `VC_BRAIN_INTERNAL_JWT_SECRET` to the API's identity assertion secret and
run:

```bash
python scripts/api_capacity_benchmark.py \
  --base-url https://staging.example.com \
  --user-id user:capacity-benchmark \
  --organization-id org:capacity-benchmark \
  --email capacity-benchmark@example.com \
  --role admin \
  --allow-remote
```

Defaults are 1,000 requests and concurrency 250, which is a synchronized request
burst. To model 250 active sessions, each sending four searches with a two-second
think time and session starts spread across five seconds, add:

```bash
python scripts/api_capacity_benchmark.py \
  --base-url https://staging.example.com \
  --user-id user:capacity-benchmark \
  --organization-id org:capacity-benchmark \
  --email capacity-benchmark@example.com \
  --role admin \
  --allow-remote \
  --session-count 250 \
  --requests-per-session 4 \
  --think-time-ms 2000 \
  --session-start-spread-ms 5000
```

The session mode sends 1,000 total requests. Both modes are bounded by the CLI
(10,000 requests and 1,000 concurrent requests maximum). Lower concurrency for
local or constrained environments, for example `--requests 100 --concurrency 10`.
Remote targets require HTTPS and the explicit `--allow-remote` flag. Run only
against an isolated staging deployment and its disposable benchmark organization;
never run this load against production.
The selected user must be an active organization member matching the assertion
role and email. Assertions expire after 110 seconds and are refreshed per
request. Use only a preloaded, disposable benchmark organization when suitable.
