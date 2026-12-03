#!/usr/bin/env python3
"""Exercise PostgreSQL-backed job enqueue, claim, checkpoint, and finish paths.

This is a synthetic queue benchmark. Worker time is modeled with fixed sleeps;
it never invokes model, search, storage, or notification providers.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import queue
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

MAX_JOBS = 10_000
MAX_WORKERS = 100
MAX_PROVIDER_LATENCY_MS = 30_000


def validate_target(
    *,
    database_url: str,
    organization_id: str,
    actor_user_id: str,
    jobs: int,
    workers: int,
    provider_latency_ms: int,
    confirm_disposable: bool,
) -> None:
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ValueError("database URL must identify a PostgreSQL server")
    hostname = parsed.hostname.lower()
    try:
        local_host = (
            hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        )
    except ValueError:
        local_host = False
    if not local_host:
        raise ValueError("benchmark refuses non-local databases")
    database_name = parsed.path.lstrip("/").split("/", 1)[0].lower()
    if "benchmark" not in database_name:
        raise ValueError(
            "database name must contain 'benchmark' to prove it is disposable"
        )
    if "benchmark" not in organization_id.casefold():
        raise ValueError(
            "organization id must contain 'benchmark' to prove it is disposable"
        )
    if not actor_user_id.strip():
        raise ValueError("actor user id is required")
    if not confirm_disposable:
        raise ValueError("explicit disposable-database confirmation is required")
    if not 1 <= jobs <= MAX_JOBS:
        raise ValueError(f"jobs must be between 1 and {MAX_JOBS}")
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be between 1 and {MAX_WORKERS}")
    if not 0 <= provider_latency_ms <= MAX_PROVIDER_LATENCY_MS:
        raise ValueError(
            f"provider latency must be between 0 and {MAX_PROVIDER_LATENCY_MS} ms"
        )


def percentile_summary(samples: list[float]) -> dict[str, float]:
    if not samples:
        return {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0}
    values = sorted(float(sample) for sample in samples)

    def percentile(p: float) -> float:
        rank = (len(values) - 1) * p
        lower = int(rank)
        upper = min(lower + 1, len(values) - 1)
        return round(
            values[lower] + (values[upper] - values[lower]) * (rank - lower), 2
        )

    return {
        "p50_ms": percentile(0.5),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
    }


def build_report(
    *,
    requested_jobs: int,
    succeeded_jobs: int,
    failed_jobs: int,
    worker_count: int,
    provider_latency_ms: int,
    enqueue_seconds: float,
    worker_seconds: float,
    queue_wait_samples_ms: list[float],
    job_elapsed_samples_ms: list[float],
) -> dict[str, object]:
    total_finished = succeeded_jobs + failed_jobs
    return {
        "scope": "synthetic_queue_jobs_with_mocked_provider_latency",
        "hosted_capacity_claim": False,
        "provider_calls": 0,
        "requested_jobs": requested_jobs,
        "succeeded_jobs": succeeded_jobs,
        "failed_jobs": failed_jobs,
        "worker_count": worker_count,
        "mock_provider_latency_ms_per_job": provider_latency_ms,
        "mock_provider_total_seconds": round(
            requested_jobs * provider_latency_ms / 1000, 3
        ),
        "enqueue_seconds": round(enqueue_seconds, 3),
        "worker_seconds": round(worker_seconds, 3),
        "jobs_per_second": round(total_finished / worker_seconds, 2)
        if worker_seconds
        else 0,
        "queue_wait": percentile_summary(queue_wait_samples_ms),
        "job_elapsed": percentile_summary(job_elapsed_samples_ms),
    }


def benchmark_complete(report: dict[str, object]) -> bool:
    return (
        report.get("all_jobs_finished") is True
        and report.get("failed_jobs") == 0
        and report.get("succeeded_jobs") == report.get("requested_jobs")
    )


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[1]


def run_benchmark(
    *,
    database_url: str,
    organization_id: str,
    actor_user_id: str,
    jobs: int,
    workers: int,
    provider_latency_ms: int,
) -> dict[str, object]:
    root = str(_repository_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    os.environ["VC_BRAIN_DATABASE_URL"] = database_url

    from api.database import tenant_connection
    from api.jobs import PostgresJobRepository

    repository = PostgresJobRepository()
    run_id = uuid.uuid4().hex
    job_ids = [str(uuid.uuid4()) for _ in range(jobs)]
    finished = queue.Queue()
    errors: list[str] = []
    error_lock = threading.Lock()
    worker_prefix = f"queue-benchmark-{run_id[:10]}"

    try:
        enqueue_start = time.perf_counter()
        with (
            tenant_connection(organization_id, actor_user_id) as connection,
            connection.cursor() as cursor,
        ):
            cursor.executemany(
                """INSERT INTO vc_jobs
                         (id,organization_id,job_type,idempotency_key,status,payload,created_by)
                       VALUES (%s,%s,'evaluation',%s,'queued',%s::jsonb,%s)""",
                [
                    (
                        job_id,
                        organization_id,
                        f"{worker_prefix}:{index}",
                        json.dumps(
                            {
                                "benchmark_run": run_id,
                                "mock_provider_latency_ms": provider_latency_ms,
                            }
                        ),
                        actor_user_id,
                    )
                    for index, job_id in enumerate(job_ids)
                ],
            )
            cursor.executemany(
                """INSERT INTO vc_job_stages
                         (id,organization_id,job_id,stage_key,status)
                       VALUES (%s,%s,%s,'mocked_provider', 'queued')""",
                [(str(uuid.uuid4()), organization_id, job_id) for job_id in job_ids],
            )
            cursor.executemany(
                """INSERT INTO vc_job_events (organization_id,job_id,event_type,payload)
                       VALUES (%s,%s,'queued',%s::jsonb)""",
                [
                    (
                        organization_id,
                        job_id,
                        json.dumps(
                            {"stage": "mocked_provider", "benchmark_run": run_id}
                        ),
                    )
                    for job_id in job_ids
                ],
            )
        enqueue_seconds = time.perf_counter() - enqueue_start

        def consume(worker_number: int) -> None:
            worker_id = f"{worker_prefix}:{worker_number}"
            while True:
                try:
                    lease = repository.claim_next(
                        organization_id, worker_id, lease_seconds=90
                    )
                except Exception as exc:  # noqa: BLE001 - preserve DB failures while other workers drain
                    with error_lock:
                        errors.append(f"claim:{exc.__class__.__name__}")
                    return
                if lease is None:
                    return
                claimed_at = time.perf_counter()
                try:
                    time.sleep(provider_latency_ms / 1000)
                    repository.checkpoint(
                        lease,
                        "mocked_provider",
                        "succeeded",
                        {"provider_calls": 0, "mock_latency_ms": provider_latency_ms},
                        duration_ms=provider_latency_ms,
                    )
                    repository.finish(lease, "succeeded")
                    finished.put(
                        (lease.job_id, (time.perf_counter() - claimed_at) * 1000)
                    )
                except Exception as exc:  # noqa: BLE001 - record unexpected failures on the real queue
                    with error_lock:
                        errors.append(f"job:{exc.__class__.__name__}")
                    try:
                        repository.finish(
                            lease, "failed", failure_code="benchmark_worker_error"
                        )
                    except Exception:  # noqa: BLE001, S110 - preserve the original job error
                        pass
                    finished.put(
                        (lease.job_id, (time.perf_counter() - claimed_at) * 1000)
                    )

        worker_start = time.perf_counter()
        threads = [
            threading.Thread(target=consume, args=(index,), daemon=True)
            for index in range(workers)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        worker_seconds = time.perf_counter() - worker_start

        elapsed_samples: list[float] = []
        while not finished.empty():
            _job_id, elapsed_ms = finished.get_nowait()
            elapsed_samples.append(elapsed_ms)

        with (
            tenant_connection(organization_id, actor_user_id) as connection,
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """SELECT count(*) FILTER (WHERE status='succeeded'),
                              count(*) FILTER (WHERE status<>'succeeded'),
                              percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM (started_at-created_at))*1000),
                              percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM (started_at-created_at))*1000),
                              percentile_cont(0.99) WITHIN GROUP (ORDER BY extract(epoch FROM (started_at-created_at))*1000)
                       FROM vc_jobs WHERE organization_id=%s AND id=ANY(%s)""",
                (organization_id, job_ids),
            )
            succeeded_jobs, failed_jobs, q50, q95, q99 = cursor.fetchone()
        # Keep driver-reported success in the summary consistent with persisted final state.
        queue_summary = {
            "p50_ms": round(q50 or 0, 2),
            "p95_ms": round(q95 or 0, 2),
            "p99_ms": round(q99 or 0, 2),
        }
        report = build_report(
            requested_jobs=jobs,
            succeeded_jobs=succeeded_jobs,
            failed_jobs=failed_jobs,
            worker_count=workers,
            provider_latency_ms=provider_latency_ms,
            enqueue_seconds=enqueue_seconds,
            worker_seconds=worker_seconds,
            queue_wait_samples_ms=[
                queue_summary["p50_ms"],
                queue_summary["p95_ms"],
                queue_summary["p99_ms"],
            ],
            job_elapsed_samples_ms=elapsed_samples,
        )
        report["queue_wait"] = queue_summary
        report["worker_errors"] = len(errors)
        report["worker_error_types"] = sorted(set(errors))
        report["all_jobs_finished"] = succeeded_jobs + failed_jobs == jobs
        return report
    finally:
        # Only generated job IDs are removed; company/evaluation rows are never touched.
        try:
            with (
                tenant_connection(organization_id, actor_user_id) as connection,
                connection.cursor() as cursor,
            ):
                cursor.execute(
                    "DELETE FROM vc_jobs WHERE organization_id=%s AND id=ANY(%s)",
                    (organization_id, job_ids),
                )
        finally:
            from api.database import close_database_pool

            close_database_pool()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url", default=os.getenv("VC_BRAIN_DATABASE_URL", "")
    )
    parser.add_argument("--organization-id", required=True)
    parser.add_argument(
        "--actor-user-id",
        required=True,
        help="Existing member in the disposable benchmark organization",
    )
    parser.add_argument("--jobs", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--provider-latency-ms", type=int, default=25)
    parser.add_argument("--confirm-disposable-database", action="store_true")
    args = parser.parse_args()
    try:
        validate_target(
            database_url=args.database_url,
            organization_id=args.organization_id,
            actor_user_id=args.actor_user_id,
            jobs=args.jobs,
            workers=args.workers,
            provider_latency_ms=args.provider_latency_ms,
            confirm_disposable=args.confirm_disposable_database,
        )
        report = run_benchmark(
            database_url=args.database_url,
            organization_id=args.organization_id,
            actor_user_id=args.actor_user_id,
            jobs=args.jobs,
            workers=args.workers,
            provider_latency_ms=args.provider_latency_ms,
        )
        print(json.dumps(report, indent=2))
        if not benchmark_complete(report):
            raise SystemExit("Queue benchmark did not finish every job successfully")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
