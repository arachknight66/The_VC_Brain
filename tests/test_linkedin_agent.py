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
