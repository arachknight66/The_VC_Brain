from __future__ import annotations

import pytest

from agents.thesis_matching_agent import parse_fund_thesis, run_for_fund
from memory.models import FounderRecord


def _screened(thesis: str, **fields) -> bool:
    record = FounderRecord(name="Ada", company_name="Acme", source_channel="inbound", raw_inputs=fields)
    run_for_fund(record, thesis)
    assert bool(record.screened_out_reason) is record.screened_out
    return record.screened_out


def test_reads_the_lists_that_onboarding_writes():
    assert parse_fund_thesis("Stages: Seed, Series A · Sectors: AI & Infra, FinTech · No crypto") == {
        "stages": ["seed", "series a"], "sectors": ["ai & infra", "fintech"],
    }
    assert parse_fund_thesis("European deep tech, seed only") == {"stages": [], "sectors": []}


@pytest.mark.parametrize(("thesis", "fields", "expected"), [
    ("", {"stage": "Series C", "sector": "Bakery"}, False),
    ("Stages: Series A", {"stage": "Series A"}, False),
    ("Stages: Series A", {"stage": "seed"}, True),
    ("Stages: Seed", {"stage": "Pre-Seed"}, True),
    ("Stages: Series B+", {"stage": "Series C"}, False),
    ("Stages: Seed", {}, False),
    ("Stages: Seed", {"stage": "Bridge round"}, False),
    ("Stages: Seed, Whenever", {"stage": "Series A"}, False),
    ("Sectors: FinTech", {"sector": "Healthtech"}, True),
    ("Sectors: FinTech", {"sector": "AI payments for clinics in health"}, False),
    ("Sectors: FinTech", {"sector": "AI/ML"}, False),
    ("Sectors: FinTech", {"sector": "B2B SaaS"}, False),
    ("Sectors: FinTech", {"sector": "Bakery"}, False),
    ("Sectors: Climate & Energy", {"sector": "climate tech"}, False),
    ("We never back seed fintech", {"stage": "seed", "sector": "fintech"}, False),
])
def test_screens_out_only_a_recognised_mismatch(thesis, fields, expected):
    assert _screened(thesis, **fields) is expected
