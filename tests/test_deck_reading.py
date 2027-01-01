"""The deck is compared with itself, and nothing reaches the memo that the deck does not say."""
from __future__ import annotations

import pytest

from agents import adversarial_agent, deck_reading, founder_axis_agent, idea_vs_market_agent, market_axis_agent, memo_agent
from agents.pipeline import run_pipeline
from agents.contracts import CompanySnapshotResponse, DeckReadingResponse
from api.exporting import build_ic_markdown
from memory.models import AxisScore, FounderRecord, TrustClaim

PAGES = [
    "Tidewell\nLeak detection for city water networks",
    "Problem\nCity water utilities lose about 30% of treated water before it reaches a customer.",
    "Solution\nClamp-on acoustic sensors that listen to the pipe every night.",
    "Traction\nAnnual recurring revenue: USD 420,000, up from USD 150,000 a year ago.",
    "Competition\nTwo start-ups sell inserted sensors, which need the pipe\nto be opened.",
    "Team\n11 people, 7 of them engineers.",
    "Financials\nAnnual recurring revenue: USD 380,000.\nMonthly burn: USD 95,000. Runway: 7 months.",
    "Hiring\nOur team of 14 works from two offices.",
]


@pytest.fixture
def record() -> FounderRecord:
    return FounderRecord(
        name="Mara Ilvesten", company_name="Tidewell", source_channel="inbound",
        raw_inputs={
            "deck_text": "\n\n".join(PAGES),
            "source_pages": [{"page_number": number, "text": text} for number, text in enumerate(PAGES, 1)],
        },
    )


def answer(monkeypatch, **fields):
    empty = dict(problem=[], product=[], market=[], competition=[], financials=[], conflicts=[])
    response = DeckReadingResponse.model_validate({**empty, **fields}) if fields.get("ok", True) else None
    monkeypatch.setattr(deck_reading, "chat_structured", lambda *args, **kwargs: response)


def test_two_figures_under_one_label_are_found_without_a_model(monkeypatch, record):
    answer(monkeypatch, ok=False)

    reading = deck_reading.read_deck(record)

    assert reading["status"] == "unavailable"
    [conflict] = reading["conflicts"]
    assert conflict["topic"] == "Annual recurring revenue"
    assert (conflict["first"]["page"], conflict["second"]["page"]) == (4, 7)


def test_the_model_can_add_a_conflict_only_with_the_decks_own_words(monkeypatch, record):
    team = "11 people, 7 of them engineers."
    answer(monkeypatch, conflicts=[
        {"topic": "team size", "first_quote": team, "second_quote": "Our team of 14 works from two offices."},
        {"topic": "invented", "first_quote": team, "second_quote": "We are 90 people."},
        {"topic": "same figure", "first_quote": team, "second_quote": "7 of them engineers."},
        {"topic": "no figure", "first_quote": team, "second_quote": "Leak detection for city water networks"},
        {"topic": "revenue again", "first_quote": "Annual recurring revenue: USD 380,000.",
         "second_quote": "Annual recurring revenue: USD 420,000, up from USD 150,000 a year ago."},
    ])

    topics = [conflict["topic"] for conflict in deck_reading.read_deck(record)["conflicts"]]

    assert topics == ["Annual recurring revenue", "team size"]


def test_a_paraphrase_is_dropped_and_a_line_break_is_not_a_paraphrase(monkeypatch, record):
    answer(monkeypatch, competition=[
        "Two start-ups sell inserted sensors, which need the pipe to be opened.",
        "Competitors sell sensors that are hard to install.",
    ])

    assert deck_reading.read_deck(record)["competition"] == [
        {"text": "Two start-ups sell inserted sensors, which need the pipe to be opened.", "page": 5},
    ]


def test_a_deck_that_agrees_with_itself_has_no_conflict(monkeypatch, record):
    record.raw_inputs["deck_text"] = "Revenue: USD 420,000\n\nRevenue: 420,000 dollars\nTeam: 11\nRunway: 7 months"
    answer(monkeypatch)

    assert deck_reading.read_deck(record)["conflicts"] == []


def finished(monkeypatch, record) -> dict:
    answer(monkeypatch, problem=[PAGES[1].splitlines()[1]], product=[PAGES[2].splitlines()[1]],
           competition=["Two start-ups sell inserted sensors, which need the pipe to be opened."],
           financials=["Annual recurring revenue: USD 380,000."])
    record.deck_reading = deck_reading.read_deck(record)
    record.trust_claims = [TrustClaim(claim_text="11 people, 7 of them engineers.", source_page_number=6)]
    record.axis_scores = {
        "founder": AxisScore(rating="solid", score=70, rationale="FOUNDER REASONING"),
        "market": AxisScore(rating="neutral", score=66, rationale="MARKET REASONING"),
        "idea_vs_market": AxisScore(rating="strong_fit", score=78, rationale="IDEA REASONING"),
    }
    record.adversarial_view = {"key_risks": ["Slow municipal sales"]}
    monkeypatch.setattr(memo_agent, "chat_structured",
                        lambda *args, **kwargs: CompanySnapshotResponse(company_snapshot="Snapshot."))
    return memo_agent.run(record).memo


def test_the_memo_shows_the_conflict_and_the_decks_own_statements(monkeypatch, record):
    memo = finished(monkeypatch, record)

    for text in (memo["swot"]["threats"][0], memo["financials_and_round_structure"]):
        assert "420,000" in text and "380,000" in text
        assert "deck, page 4" in text and "deck, page 7" in text
    assert "lose about 30%" in memo["problem_and_product"] and "Clamp-on" in memo["problem_and_product"]
    assert "inserted sensors" in memo["competition"]
    assert "Adversarial review: Slow municipal sales" in memo["swot"]["threats"]
    assert "no independent source found" in memo["traction_and_kpis"]


@pytest.mark.parametrize("claim, other", [
    ("Annual recurring revenue: USD 420,000, up from USD 150,000 a year ago", "USD 380,000"),
    ("ARR is USD 380,000", "USD 420,000"),
    ("Monthly burn: USD 95,000", None),
    ("A pilot costs USD 420,000", None),
])
def test_a_disputed_figure_is_marked_wherever_a_claim_repeats_it(monkeypatch, record, claim, other):
    answer(monkeypatch)
    record.deck_reading = deck_reading.read_deck(record)
    record.trust_claims = [TrustClaim(claim_text=claim, source_page_number=4)]

    line = memo_agent._traction_and_kpis(record)

    assert ("⚠ disputed: the deck also says" in line) == (other is not None)
    assert other is None or other in line.split("disputed")[1]


def test_the_memo_gives_a_trend_only_when_there_is_one(monkeypatch, record):
    prompts = []
    monkeypatch.setattr(memo_agent, "chat_structured", lambda system, user, *_: prompts.append(user))
    for trend in ("stable", "declining"):
        record.founder_score.value, record.founder_score.trend = 54.0, trend
        memo_agent._company_snapshot(record)

    assert prompts[0].endswith("Founder Score: 54/100.")
    assert prompts[1].endswith("Founder Score: 54/100 (declining since the previous deck).")


def test_the_memo_says_things_once_and_never_as_code(monkeypatch, record):
    memo = finished(monkeypatch, record)
    package = build_ic_markdown(company_name="Tidewell", evaluation={"result": {"memo": memo}},
                                claims=[], evidence=[], decisions=[])
    body = package.split("## Adversarial review")[0]

    for reasoning in ("FOUNDER REASONING", "MARKET REASONING", "IDEA REASONING"):
        assert body.count(reasoning) == 1
    assert "['" not in body and "model_opinion" not in body
    assert not any("Market" in line for line in memo["swot"]["strengths"])


def test_the_memo_does_not_call_a_topic_missing_when_the_deck_was_not_read(monkeypatch, record):
    answer(monkeypatch, ok=False)
    record.deck_reading = deck_reading.read_deck(record)
    assert memo_agent._competition(record).startswith("Not assessed")

    answer(monkeypatch)
    record.deck_reading = deck_reading.read_deck(record)
    assert memo_agent._competition(record) == "No statement about competitors was found in the deck."


def test_the_adversarial_reviewer_sees_the_conflict_and_a_stored_record_keeps_it(monkeypatch, record):
    answer(monkeypatch)
    record.deck_reading = deck_reading.read_deck(record)
    restored = FounderRecord.from_dict(record.to_dict())

    bundle = adversarial_agent._evidence_bundle(restored)

    assert bundle["deck_conflicts"] == record.deck_reading["conflicts"] != []
    assert "disagrees with itself" in adversarial_agent._stub_bear_case(bundle)["unresolved_red_flags"][0]


def test_every_score_is_told_about_the_conflict_before_it_is_set(monkeypatch, record):
    """The whole pipeline, with the model unavailable: the order and the prompts are what count."""
    from utils import openai_client, tavily_client

    prompts, stages = {}, []
    answer(monkeypatch, ok=False)
    for name, agent in (("founder", founder_axis_agent), ("market", market_axis_agent), ("idea", idea_vs_market_agent)):
        monkeypatch.setattr(agent, "chat_structured", lambda system, user, *_, name=name, **__: prompts.update({name: (system, user)}))
    monkeypatch.setattr(openai_client, "_client", object())
    monkeypatch.setattr(tavily_client, "_client", None)

    class Store:
        find_by_name = upsert = staticmethod(lambda *args, **kwargs: None)

    run_pipeline(record, Store(), checkpoint=lambda stage, status, *_: stages.append((stage, status)))

    assert stages.index(("deck_reading", "partial")) < stages.index(("founder_axis", "running"))
    assert set(prompts) == {"founder", "market", "idea"}
    for system, user in prompts.values():
        assert "Never state a disputed figure as fact" in system
        untrusted = user.split("</untrusted_founder_input>")[0]
        assert "USD 150,000 a year ago.\" (page 4) versus \"Annual recurring revenue: USD 380,000.\" (page 7)" in untrusted


def test_a_consistent_deck_gives_the_scores_nothing_to_doubt(monkeypatch, record):
    answer(monkeypatch)
    record.raw_inputs["deck_text"] = "Annual recurring revenue: USD 380,000."
    assert deck_reading.conflicts_for_prompt(deck_reading.run(record)) == "(none found)"

    record.raw_inputs["deck_text"] = ""
    assert deck_reading.run(record).deck_reading == {}
