# PostgreSQL job-queue capacity benchmark

This benchmark measures database-backed synthetic queue insertion, leased claim,
stage checkpoint, fenced completion, and a fixed mocked provider delay. It does
not invoke the evaluation pipeline, model/search providers, object storage, or
Slack. It reports local disposable-database behavior only; do not use it to
claim hosted or customer-facing capacity.

## Disposable local run

Use an ephemeral PostgreSQL 16 container with no persistent volume and a database
whose name includes `benchmark`. The runner refuses remote hosts, a database
without that name marker, an organization id without `benchmark`, unbounded
workloads, and runs without the explicit confirmation flag.

```bash
podman run --rm -d --name vcbrain-queue-benchmark \
  -e POSTGRES_DB=vcbrain_benchmark \
  -e POSTGRES_PASSWORD="$VC_BENCH_ADMIN_PASSWORD" \
  -e VC_BRAIN_RUNTIME_DB_PASSWORD="$VC_BENCH_RUNTIME_PASSWORD" \
  -p 127.0.0.1:55433:5432 \
  -v "$PWD/docker/postgres/init:/docker-entrypoint-initdb.d:ro" \
  pgvector/pgvector:pg16
```

Wait for `pg_isready`, then apply the checked-in migrations and create a new
disposable organization with one admin:

```bash
export VC_BRAIN_MIGRATION_DATABASE_URL="postgresql://postgres:$VC_BENCH_ADMIN_PASSWORD@127.0.0.1:55433/vcbrain_benchmark"
export VC_BRAIN_RUNTIME_DB_ROLE=vc_runtime
python scripts/migrate_postgres.py

export VC_BRAIN_BOOTSTRAP_DATABASE_URL="$VC_BRAIN_MIGRATION_DATABASE_URL"
python scripts/bootstrap_organization.py \
  --name "Disposable Queue Benchmark" \
  --admin-email "queue-bench@example.invalid" \
  --organization-id "org:queue-benchmark-local"
```

Run with the non-privileged runtime credential. The default workload is 1,000
jobs, eight worker threads, and 25 ms of deterministic mocked provider latency:

```bash
export VC_BRAIN_DATABASE_URL="postgresql://vc_runtime:$VC_BENCH_RUNTIME_PASSWORD@127.0.0.1:55433/vcbrain_benchmark"
python scripts/job_queue_capacity_benchmark.py \
  --organization-id org:queue-benchmark-local \
  --actor-user-id user:queue-bench@example.invalid \
  --confirm-disposable-database
```

The benchmark inserts only synthetic `evaluation`-typed jobs (not company or
evaluation records), processes them using the real PostgreSQL job repository,
and deletes only its generated job IDs in a `finally` cleanup. The run does not
change organization records or contact external services. Stop the container
when finished; its database is disposable.

The JSON output separates enqueue time, queue wait, worker wall time, and the
modeled provider delay. Record the PostgreSQL/container version, workload
arguments, and local machine details alongside results when comparing runs.
Repeat runs and cold-start measurements are separate from this warm queue test.
