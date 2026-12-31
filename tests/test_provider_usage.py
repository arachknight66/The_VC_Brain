from decimal import Decimal
from types import SimpleNamespace

import pytest

from utils.provider_usage import EvaluationUsage, ProviderBudgetExceeded


def test_provider_request_is_blocked_before_it_exceeds_reserved_budget():
    usage = EvaluationUsage(
        reservation_usd=Decimal("0.0001"),
        input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("1"),
        tavily_price_per_query=Decimal("0.01"),
    )
    with pytest.raises(ProviderBudgetExceeded):
        usage.reserve_model_call(100)
    assert usage.provider_calls == 0
    assert usage.budget_exhausted is True


def test_usage_accounts_tokens_search_and_uncertain_outcomes_conservatively():
    usage = EvaluationUsage(
        reservation_usd=Decimal("0.02"),
        input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("2"),
        tavily_price_per_query=Decimal("0.001"),
    )
    usage.reserve_model_call(300)
    usage.record_model_response(SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40),
    ))
    usage.reserve_search()

    assert usage.prompt_tokens == 100
    assert usage.completion_tokens == 40
    assert usage.search_queries == 1
    assert usage.actual_cost_estimate_usd == Decimal("0.00118")
    assert usage.settlement_usd == usage.actual_cost_estimate_usd
    # A call with a receipt holds its cost, no longer its worst case.
    assert usage.maximum_reserved_usd == usage.actual_cost_estimate_usd

    usage.uncertain_outcome = True
    assert usage.settlement_usd == Decimal("0.02")


def test_missing_provider_usage_keeps_full_reservation():
    usage = EvaluationUsage(
        reservation_usd=Decimal("0.01"),
        input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("1"),
        tavily_price_per_query=Decimal("0.001"),
    )
    usage.reserve_model_call(10)
    usage.record_model_response(SimpleNamespace(usage=None))
    assert usage.unmetered_calls == 1
    assert usage.settlement_usd == Decimal("0.01")


def test_vision_images_are_included_in_conservative_preflight_reservation():
    usage = EvaluationUsage(
        reservation_usd=Decimal("0.011"),
        input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("1"),
        tavily_price_per_query=Decimal("0.001"),
    )
    usage.reserve_vision_call(100, 2)
    assert usage.provider_calls == 1
    assert usage.maximum_reserved_usd == Decimal("0.01052")
    with pytest.raises(ProviderBudgetExceeded):
        usage.reserve_vision_call(100, 5)


def test_vision_preflight_rejects_unbounded_image_count():
    usage = EvaluationUsage(
        reservation_usd=Decimal("1"),
        input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("1"),
        tavily_price_per_query=Decimal("0.001"),
    )
    with pytest.raises(ProviderBudgetExceeded):
        usage.reserve_vision_call(10, 6)
