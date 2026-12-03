from decimal import Decimal

from api.sourcing_budget import PAID_SEARCH_SOURCES, _search_price


def test_paid_search_source_set_tracks_indexed_provider_sources():
    assert PAID_SEARCH_SOURCES == {"producthunt", "x", "substack", "devpost", "linkedin"}


def test_search_price_requires_a_positive_finite_amount(monkeypatch):
    for value in ("", "0", "-1", "NaN", "Infinity", "not-a-price"):
        monkeypatch.setenv("VC_BRAIN_TAVILY_USD_PER_SEARCH", value)
        assert _search_price() is None
    monkeypatch.setenv("VC_BRAIN_TAVILY_USD_PER_SEARCH", "0.025")
    assert _search_price() == Decimal("0.025")
