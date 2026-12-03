#!/usr/bin/env python3
"""Set the global provider-spend limits; spending stays disabled by default."""
from __future__ import annotations

import argparse
import os
from decimal import Decimal, InvalidOperation


def positive_or_zero(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("enter a decimal amount") from exc
    if not amount.is_finite() or amount < 0:
        raise argparse.ArgumentTypeError("amount must be finite and non-negative")
    return amount


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily-limit-usd", required=True, type=positive_or_zero)
    parser.add_argument("--monthly-limit-usd", required=True, type=positive_or_zero)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--enable", action="store_true", help="explicitly enable bounded live provider work")
    mode.add_argument("--disable", action="store_true", help="keep provider work disabled")
    args = parser.parse_args()
    if args.enable and (args.daily_limit_usd <= 0 or args.monthly_limit_usd <= 0):
        parser.error("both limits must be positive before spending can be enabled")

    database_url = os.getenv("VC_BRAIN_BUDGET_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("Set VC_BRAIN_BUDGET_DATABASE_URL to a dedicated privileged operator connection")
    try:
        import psycopg
    except ImportError as exc:
        parser.error("Install requirements.txt, including psycopg[binary]")
        raise exc

    with psycopg.connect(database_url, connect_timeout=10) as connection:
        row = connection.execute(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        if not row or not row[0]:
            parser.error("Platform budget changes require an operator connection with BYPASSRLS")
        connection.execute(
            """UPDATE vc_platform_budget
               SET daily_limit_usd = %s, monthly_limit_usd = %s,
                   spending_enabled = %s, updated_at = now()
               WHERE id = 1""",
            (args.daily_limit_usd, args.monthly_limit_usd, args.enable),
        )
    state = "enabled" if args.enable else "disabled"
    print(f"Platform provider spending is {state}; daily cap ${args.daily_limit_usd}, monthly cap ${args.monthly_limit_usd}.")
    print("Organization caps and a positive per-evaluation reservation are also required before a job can call a provider.")


if __name__ == "__main__":
    main()
