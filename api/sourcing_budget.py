"""Shared source pricing configuration for durable sourcing jobs."""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation

PAID_SEARCH_SOURCES = frozenset({"producthunt", "x", "substack", "devpost", "linkedin"})


def _search_price() -> Decimal | None:
    value = os.getenv("VC_BRAIN_TAVILY_USD_PER_SEARCH", "").strip()
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None
