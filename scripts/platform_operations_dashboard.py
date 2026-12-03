#!/usr/bin/env python3
"""Print a read-only platform operations dashboard from a dedicated operator connection."""
from __future__ import annotations

import argparse
import json
import os

from api.platform_operations import platform_operations_overview


def render_text(report: dict) -> str:
    budget = report["platform_budget"]
    queue = report["queue"]
    usage = report["provider_usage"]
    notifications = report["notifications"]
    storage = report["storage"]
    lines = [
        "VC Brain · platform operations",
        f"Provider spend: {'enabled' if budget['spending_enabled'] else 'disabled'} · "
        f"daily cap ${budget['daily_limit_usd']:.2f} · monthly cap ${budget['monthly_limit_usd']:.2f}",
        f"Spend: ${usage['today_usd']:.2f} today · ${usage['month_usd']:.2f} this month · "
        f"${usage['last_30_days_usd']:.2f} last 30 days",
        f"Reservations: ${usage['outstanding_reservations_usd']:.2f} outstanding · "
        f"{queue['provider_decisions_pending']} provider decisions awaiting review",
        f"Jobs: {queue['queued']} queued · {queue['running']} running · "
        f"{queue['awaiting_review']} awaiting review · {queue['failed_last_7d']} failed in 7 days · "
        f"{queue['expired_leases']} expired leases",
        f"Notifications: {notifications['queued']} queued · {notifications['delivering']} delivering · "
        f"{notifications['failed']} failed",
        f"Organizations: {storage['active_organizations']} active · "
        f"{storage['deletion_pending_organizations']} deletion pending",
        f"Tracked storage: {storage['artifact_bytes']} artifact bytes · "
        f"{storage['unexpired_export_bytes']} unexpired export bytes · {storage['reserved_bytes']} reserved bytes",
        "Highest usage organizations (up to 20):",
    ]
    lines.extend(
        f"  {row['name']} ({row['organization_id']}): ${row['last_30_days_usd']:.2f} recent · "
        f"${row['outstanding_reservations_usd']:.2f} reserved"
        for row in report["highest_usage_organizations"]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON instead of terminal text")
    args = parser.parse_args()
    database_url = os.getenv("VC_BRAIN_BUDGET_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("Set VC_BRAIN_BUDGET_DATABASE_URL to the dedicated privileged operator connection")
    try:
        import psycopg
    except ImportError as exc:
        parser.error("Install requirements.txt, including psycopg[binary]")
        raise exc

    with psycopg.connect(database_url, connect_timeout=10, options="-c default_transaction_read_only=on") as connection:
        report = platform_operations_overview(connection)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    else:
        print(render_text(report))


if __name__ == "__main__":
    main()
