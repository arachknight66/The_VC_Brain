"""Spend ledger for paid model calls made while somebody waits (chat, AI search).

Jobs reserve one amount per attempt. Here each call reserves its own worst case
just before it is sent and settles to its real cost afterwards, through the same
database functions and caps that embeddings and evaluations use.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Iterator

from api.database import tenant_connection
from utils.provider_usage import EvaluationUsage, ProviderBudgetExceeded, track_evaluation_usage

logger = logging.getLogger(__name__)

_NANO_USD = Decimal("0.000000001")


@dataclass
class InteractiveUsage(EvaluationUsage):
    """Allows one model call, and only after the database has reserved its cost."""

    organization_id: str = ""
    user_id: str = ""
    reservation_id: str | None = None

    def _hold(self, upper_bound: Decimal) -> None:
        if self.reservation_id is not None:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("An interactive request may make one model call")
        estimate = upper_bound.quantize(_NANO_USD, rounding=ROUND_CEILING)
        reservation_id = f"interactive_{uuid.uuid4().hex}"
        try:
            with tenant_connection(self.organization_id, self.user_id) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT vc_reserve_semantic_embedding_usage(%s,%s,%s)",
                        (self.organization_id, reservation_id, str(estimate)),
                    )
                    row = cursor.fetchone()
        except Exception as exc:  # no confirmed reservation, no provider call
            logger.warning("Interactive AI reservation failed (%s)", exc.__class__.__name__)
            raise ProviderBudgetExceeded("The AI budget could not be checked") from exc
        if not row or not row[0]:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("AI spending is off or its cap is used up")
        self.reservation_id = reservation_id
        self.reservation_usd = estimate
        super()._hold(upper_bound)

    def settle(self) -> None:
        if self.reservation_id is None:
            return
        # No token receipt means that the provider may still bill the call, so the
        # whole reservation stays spent.
        uncertain = self.uncertain_outcome or bool(self.unmetered_calls) or not self.prompt_tokens
        actual = self.actual_cost_estimate_usd.quantize(_NANO_USD, rounding=ROUND_CEILING)
        try:
            with tenant_connection(self.organization_id, self.user_id) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT vc_settle_semantic_embedding_usage(%s,%s,%s,%s,%s)",
                        (self.organization_id, self.reservation_id, str(actual), self.prompt_tokens, uncertain),
                    )
        except Exception as exc:  # an unsettled reservation keeps counting in full
            logger.warning("Interactive AI settlement failed (%s)", exc.__class__.__name__)


@contextmanager
def interactive_spend(organization_id: str, user_id: str) -> Iterator[InteractiveUsage]:
    usage = InteractiveUsage(
        # The database decides whether the call fits; see ``_hold``.
        reservation_usd=Decimal("Infinity"),
        search_pricing_required=False,
        organization_id=organization_id,
        user_id=user_id,
    )
    try:
        with track_evaluation_usage(usage):
            yield usage
    finally:
        usage.settle()
