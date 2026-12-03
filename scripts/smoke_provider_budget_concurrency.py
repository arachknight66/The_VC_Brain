#!/usr/bin/env python3
"""Exercise platform and organization spend caps under real PostgreSQL concurrency.

Run only against a disposable database after migrations, with both migration-owner
and runtime URLs set. The script temporarily changes the singleton platform cap
and restores it even if an assertion fails.
"""
from __future__ import annotations

import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.jobs import JobLease, PostgresJobRepository
from api.database import tenant_connection


def main() -> None:
    if os.getenv("VC_BRAIN_BUDGET_SMOKE_CONFIRM_DISPOSABLE_DB") != "1":
        raise SystemExit("Set VC_BRAIN_BUDGET_SMOKE_CONFIRM_DISPOSABLE_DB=1 only for a disposable database")
    owner_url = os.getenv("VC_BRAIN_MIGRATION_DATABASE_URL", "").strip()
    runtime_url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip()
    if not owner_url or not runtime_url:
        raise SystemExit("Set VC_BRAIN_MIGRATION_DATABASE_URL and VC_BRAIN_DATABASE_URL")
    prefix = f"budget-smoke-{uuid.uuid4().hex[:12]}"
    organizations = [f"{prefix}-org-{index}" for index in range(3)]
    users = [f"{prefix}-user-{index}" for index in range(3)]
    previous_platform_budget = None
    repository = PostgresJobRepository()

    with psycopg.connect(owner_url) as owner:
        previous_platform_budget = owner.execute(
            "SELECT id,daily_limit_usd,monthly_limit_usd,spending_enabled FROM vc_platform_budget WHERE id=1 FOR UPDATE"
        ).fetchone()
        daily_spend = owner.execute(
            "SELECT COALESCE(SUM(COALESCE(settled_usd,estimated_usd)),0) FROM vc_platform_usage_reservations WHERE reserved_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
        ).fetchone()[0]
        monthly_spend = owner.execute(
            "SELECT COALESCE(SUM(COALESCE(settled_usd,estimated_usd)),0) FROM vc_platform_usage_reservations WHERE reserved_at >= date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
        ).fetchone()[0]
        try:
            for index, organization_id in enumerate(organizations):
                user_id = users[index]
                owner.execute("INSERT INTO vc_organizations(id,name) VALUES (%s,%s)", (organization_id, organization_id))
                owner.execute("INSERT INTO vc_users(id,email,display_name) VALUES (%s,%s,%s)", (user_id, f"{user_id}@example.invalid", user_id))
                owner.execute("INSERT INTO vc_memberships(id,organization_id,user_id,role) VALUES (%s,%s,%s,'admin')", (f"{prefix}-member-{index}", organization_id, user_id))
                owner.execute(
                    "INSERT INTO vc_organization_budgets(organization_id,daily_limit_usd,monthly_limit_usd,spending_enabled) VALUES (%s,1,1,true)",
                    (organization_id,),
                )
            owner.execute(
                "UPDATE vc_platform_budget SET daily_limit_usd=%s,monthly_limit_usd=%s,spending_enabled=true WHERE id=1",
                (daily_spend + Decimal("1.0000"), monthly_spend + Decimal("1.0000")),
            )
            owner.commit()

            # Two organizations race for a shared platform cap that can fund only
            # one reservation. The singleton row lock must serialize both calls.
            platform_leases = [
                _create_running_job(owner_url, prefix, organizations[index], users[index], f"platform-{index}", f"platform-worker-{index}")
                for index in (0, 1)
            ]
            platform_results = _race(repository, platform_leases, Decimal("0.60"))
            if sum(platform_results) != 1:
                raise AssertionError(f"Platform cap admitted {sum(platform_results)} concurrent $0.60 reservations: {platform_results}")

            # Two jobs in one organization race against its independent cap.
            with psycopg.connect(owner_url) as owner:
                owner.execute(
                    "UPDATE vc_platform_budget SET daily_limit_usd=%s,monthly_limit_usd=%s WHERE id=1",
                    (daily_spend + Decimal("5.0000"), monthly_spend + Decimal("5.0000")),
                )
                owner.commit()
                owner.execute(
                    "UPDATE vc_organization_budgets SET daily_limit_usd=1,monthly_limit_usd=1,spending_enabled=true WHERE organization_id=%s",
                    (organizations[2],),
                )
                owner.commit()
            organization_leases = [
                _create_running_job(owner_url, prefix, organizations[2], users[2], f"organization-{index}", f"organization-worker-{index}")
                for index in (0, 1)
            ]
            organization_results = _race(repository, organization_leases, Decimal("0.60"))
            if sum(organization_results) != 1:
                raise AssertionError(f"Organization cap admitted {sum(organization_results)} concurrent $0.60 reservations: {organization_results}")

            accepted = organization_leases[organization_results.index(True)]
            _settle_uncertain(owner_url, accepted)
            retry = JobLease(
                accepted.job_id, accepted.organization_id, accepted.job_type, accepted.payload,
                "organization-retry-worker", 2, 2, accepted.created_by,
            )
            with psycopg.connect(owner_url) as owner:
                owner.execute(
                    "UPDATE vc_jobs SET attempt_count=2,lease_owner=%s,fencing_token=2,lease_expires_at=now()+interval '60 seconds' WHERE organization_id=%s AND id=%s",
                    (retry.worker_id, retry.organization_id, retry.job_id),
                )
                owner.commit()
            if repository.reserve_evaluation_budget(retry, "0.60"):
                raise AssertionError("A retry reservation ignored an earlier uncertain $0.60 charge")
            print("PostgreSQL provider budget concurrency passed: platform cap, organization cap, uncertain settlement, and retry accounting")
        finally:
            with psycopg.connect(owner_url) as owner:
                owner.execute("DELETE FROM vc_organizations WHERE id LIKE %s", (f"{prefix}-%",))
                owner.execute("DELETE FROM vc_users WHERE id LIKE %s", (f"{prefix}-%",))
                if previous_platform_budget:
                    owner.execute(
                        "UPDATE vc_platform_budget SET daily_limit_usd=%s,monthly_limit_usd=%s,spending_enabled=%s WHERE id=1",
                        previous_platform_budget[1:],
                    )
                owner.commit()


def _create_running_job(owner_url: str, prefix: str, organization_id: str, user_id: str, label: str, worker_id: str) -> JobLease:
    job_id = f"{prefix}-{label}-job"
    payload = {"evaluation_id": f"{prefix}-{label}-evaluation"}
    with psycopg.connect(owner_url) as owner:
        owner.execute(
            """INSERT INTO vc_jobs
               (id,organization_id,job_type,status,payload,attempt_count,lease_owner,lease_expires_at,
                fencing_token,created_by,started_at)
               VALUES (%s,%s,'evaluation','running',%s::jsonb,1,%s,now()+interval '60 seconds',1,%s,now())""",
            (job_id, organization_id, psycopg.types.json.Jsonb(payload), worker_id, user_id),
        )
    return JobLease(job_id, organization_id, "evaluation", payload, worker_id, 1, 1, user_id)


def _race(repository: PostgresJobRepository, leases: list[JobLease], amount: Decimal) -> list[bool]:
    barrier = Barrier(len(leases))

    def reserve(lease: JobLease) -> bool:
        barrier.wait(timeout=10)
        return repository.reserve_evaluation_budget(lease, str(amount))

    with ThreadPoolExecutor(max_workers=len(leases)) as executor:
        return list(executor.map(reserve, leases))


def _settle_uncertain(owner_url: str, lease: JobLease) -> None:
    with tenant_connection(lease.organization_id, lease.created_by or "") as connection:
        connection.execute(
            "SELECT vc_settle_evaluation_usage(%s,%s,%s,%s,%s,0,NULL,true,0,0,1,0)",
            (lease.organization_id, lease.job_id, lease.attempt_count, lease.worker_id, lease.fencing_token),
        )
    with psycopg.connect(owner_url) as owner:
        reservation = owner.execute(
            "SELECT settled_usd,outcome_uncertain FROM vc_platform_usage_reservations WHERE organization_id=%s AND job_id=%s AND attempt_count=%s",
            (lease.organization_id, lease.job_id, lease.attempt_count),
        ).fetchone()
    if reservation != (Decimal("0.600000"), True):
        raise AssertionError(f"Uncertain provider spend was not conservatively settled: {reservation}")


if __name__ == "__main__":
    main()
