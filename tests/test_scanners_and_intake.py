from __future__ import annotations

from memory.signals import Signal
from scanners import accelerators, arxiv, github, web
from scanners.orchestrator import SUPPORTED_SOURCES, run_scanners


class FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "items": [
                {
                    "id": 42,
                    "full_name": "builder/agent-stack",
                    "html_url": "https://github.com/builder/agent-stack",
                    "description": "Infrastructure for reliable agents",
                    "stargazers_count": 210,
                    "forks_count": 18,
                    "language": "Python",
                    "topics": ["agents"],
                    "owner": {"login": "builder"},
                    "created_at": "2026-01-01T00:00:00Z",
                    "pushed_at": "2026-07-18T00:00:00Z",
                }
            ]
        }


def test_github_scanner_normalizes_public_api(monkeypatch):
    monkeypatch.setattr(github.requests, "get", lambda *args, **kwargs: FakeResponse())
    signals = github.scan("agent infrastructure", max_results=3)
    assert len(signals) == 1
    assert signals[0].source == "github"
    assert signals[0].raw_payload["stars"] == 210
    assert signals[0].score > 0


def test_web_scanner_enforces_requested_public_domain(monkeypatch):
    from utils.tavily_client import SearchOutcome

    monkeypatch.setattr(
        web,
        "search_with_status",
        lambda *args, **kwargs: SearchOutcome([
            {
                "title": "Founder profile",
                "url": "https://www.linkedin.com/in/founder",
                "content": "Founder at Example",
                "score": 0.91,
            },
            {"title": "Noise", "url": "https://example.com", "content": "Ignore", "score": 1},
        ], "available"),
    )
    signals = web.scan("linkedin", "Example founder")
    assert [signal.source_url for signal in signals] == ["https://www.linkedin.com/in/founder"]
    assert signals[0].score == 91


def test_web_scanner_surfaces_provider_outage_instead_of_treating_it_as_empty(monkeypatch):
    from utils.tavily_client import SearchOutcome

    monkeypatch.setattr(web, "search_with_status", lambda *args, **kwargs: SearchOutcome([], "unavailable"))

    try:
        web.scan("linkedin", "Example founder")
    except RuntimeError as exc:
        assert str(exc) == "Indexed search provider unavailable"
    else:
        raise AssertionError("provider outage was reported as an empty search")


def test_orchestrator_returns_normalized_signals(monkeypatch):
    signal = Signal(
        source="github",
        external_id="preview-1",
        title="Preview Repository",
        source_url="https://github.com/example/preview",
        summary="Review before persistence",
        query="infra",
        score=72,
    )
    monkeypatch.setattr(github, "scan", lambda *args, **kwargs: [signal])
    result = run_scanners("infra", ["github"])
    assert len(result.signals) == 1
    assert result.signals[0].external_id == "preview-1"
    assert result.errors == {}


def test_pitch_text_validation():
    from agents.sourcing_agent import extract_pitch_text

    assert extract_pitch_text("pitch.txt", "text/plain", b"Clear company pitch") == "Clear company pitch"


class FakeArxivResponse:
    def __init__(self, xml_text: str) -> None:
        self.text = xml_text

    def raise_for_status(self) -> None:
        return None


ARXIV_SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2602.01234v1</id>
    <title>Scalable Agent Infrastructure for Venture Intelligence</title>
    <summary>We present an auditable multi-agent pipeline for investment memo synthesis.</summary>
    <published>2026-02-15T10:00:00Z</published>
    <updated>2026-02-15T10:00:00Z</updated>
    <author><name>Dr. Jane Doe</name></author>
    <author><name>Alex Smith</name></author>
    <link rel="alternate" href="https://arxiv.org/abs/2602.01234" type="text/html"/>
    <category term="cs.AI"/>
    <category term="cs.SE"/>
  </entry>
</feed>
"""


def test_arxiv_scanner_normalizes_public_api(monkeypatch):
    monkeypatch.setattr(arxiv.requests, "get", lambda *args, **kwargs: FakeArxivResponse(ARXIV_SAMPLE_XML))
    signals = arxiv.scan("agent infrastructure", max_results=3)
    assert len(signals) == 1
    signal = signals[0]
    assert signal.source == "arxiv"
    assert signal.external_id == "http://arxiv.org/abs/2602.01234v1"
    assert signal.title == "Scalable Agent Infrastructure for Venture Intelligence"
    assert signal.source_url == "https://arxiv.org/abs/2602.01234"
    assert "auditable multi-agent pipeline" in signal.summary
    assert signal.raw_payload["authors"] == ["Dr. Jane Doe", "Alex Smith"]
    assert signal.raw_payload["categories"] == ["cs.AI", "cs.SE"]
    assert signal.score > 0


def test_producthunt_scan_enforces_domain(monkeypatch):
    from utils.tavily_client import SearchOutcome

    monkeypatch.setattr(
        web,
        "search_with_status",
        lambda *args, **kwargs: SearchOutcome([
            {
                "title": "Product Launch",
                "url": "https://www.producthunt.com/posts/flowbench",
                "content": "Collaborative pipeline debugger",
                "score": 0.88,
            },
            {"title": "Noise", "url": "https://other.com/flowbench", "content": "Ignore", "score": 0.99},
        ], "available"),
    )
    signals = web.scan("producthunt", "Flowbench")
    assert [signal.source_url for signal in signals] == ["https://www.producthunt.com/posts/flowbench"]
    assert signals[0].source == "producthunt"
    assert signals[0].score == 88.0


def test_accelerator_scanner_matches_known_company():
    matched = accelerators.scan("Flowbench")
    assert len(matched) >= 1
    signal = matched[0]
    assert signal.source == "accelerator"
    assert signal.raw_payload["company"] == "Flowbench"
    assert signal.raw_payload["accelerator"] == "Y Combinator"
    assert signal.raw_payload["batch"] == "W2025"
    assert signal.score >= 90.0

    unmatched = accelerators.scan("unrelated-xyz-random-query")
    assert unmatched == []


def test_orchestrator_supports_all_sources(monkeypatch):
    assert len(SUPPORTED_SOURCES) >= 7
    for src in ("github", "arxiv", "producthunt", "accelerator", "x", "substack", "devpost", "linkedin"):
        assert src in SUPPORTED_SOURCES

    mock_signal = Signal(
        source="test",
        external_id="test-1",
        title="Test Signal",
        source_url="https://test.local/1",
        summary="Test summary",
        query="query",
        score=75.0,
    )
    monkeypatch.setattr(github, "scan", lambda *args, **kwargs: [mock_signal])
    monkeypatch.setattr(arxiv, "scan", lambda *args, **kwargs: [mock_signal])
    monkeypatch.setattr(accelerators, "scan", lambda *args, **kwargs: [mock_signal])
    monkeypatch.setattr(web, "scan", lambda *args, **kwargs: [mock_signal])

    run = run_scanners("infra", list(SUPPORTED_SOURCES))
    assert len(run.signals) == len(SUPPORTED_SOURCES)
    assert run.errors == {}
