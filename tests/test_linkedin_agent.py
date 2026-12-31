from agents import linkedin_agent
from memory.models import FounderRecord
from utils.tavily_client import SearchOutcome


def test_linkedin_agent_writes_public_evidence(monkeypatch):
    monkeypatch.setattr(
        linkedin_agent,
        "search_with_status",
        lambda *args, **kwargs: SearchOutcome(
            [
                {
                    "title": "Priya Nandakumar - Founder at Ridgeline",
                    "url": "https://www.linkedin.com/in/priya-nandakumar",
                    "content": "Public profile excerpt",
                    "score": 0.89,
                }
            ],
            "available",
        ),
    )
    record = FounderRecord(
        name="Priya Nandakumar",
        company_name="Ridgeline",
        source_channel="inbound",
        raw_inputs={"linkedin_url": "https://www.linkedin.com/in/priya-nandakumar"},
    )
    linkedin_agent.run(record)
    assert len(record.source_evidence) == 2
    observations = {item.provenance: item for item in record.source_evidence}
    assert observations["retrieved_observation"].source == "linkedin"
    assert observations["retrieved_observation"].confidence == 0.89
    assert observations["founder_assertion"].confidence == 0
    assert record.agent_statuses["linkedin_evidence"] == "succeeded"


def test_linkedin_outage_is_not_reported_as_an_empty_success(monkeypatch):
    monkeypatch.setattr(linkedin_agent, "search_with_status", lambda *args, **kwargs: SearchOutcome([], "unavailable"))
    record = FounderRecord(name="Priya Nandakumar", company_name="Ridgeline", source_channel="inbound")

    linkedin_agent.run(record)

    assert record.source_evidence == []
    assert record.agent_statuses["linkedin_evidence"] == "partial"


def test_people_who_only_share_a_name_or_a_word_are_not_stored(monkeypatch):
    def profile(title, slug, content=""):
        return {"title": title, "url": f"https://www.linkedin.com/in/{slug}", "content": content, "score": 0.9}

    monkeypatch.setattr(linkedin_agent, "search_with_status", lambda *args, **kwargs: SearchOutcome([
        profile("Mary - Social Worker at Tidewell Hospice", "stranger-1"),
        profile("Maria Tidwell", "stranger-2"),
        profile("Mara Ilvesten - Nurse at City Clinic", "namesake"),
        profile("Mara Ílvesten - CEO", "founder", "Mara Ilvesten runs Tidewell, a leak detection company."),
    ], "available"))
    record = FounderRecord(name="Mara Ilvesten", company_name="Tidewell", source_channel="inbound")

    linkedin_agent.run(record)

    assert [item.url for item in record.source_evidence] == ["https://www.linkedin.com/in/founder"]
