from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import BaseModel, ConfigDict, Field

from utils import openai_client
from utils.provider_usage import EvaluationUsage, track_evaluation_usage


class SampleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0, le=100)
    rationale: str


class FakeCompletions:
    def __init__(self, content: str):
        self.content = content
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


class FakeClient:
    def __init__(self, content: str):
        self.completions = FakeCompletions(content)
        self.chat = SimpleNamespace(completions=self.completions)


def _usage() -> EvaluationUsage:
    return EvaluationUsage(
        reservation_usd=Decimal("1"), input_price_per_million=Decimal("1"),
        output_price_per_million=Decimal("1"), search_pricing_required=False,
    )


def test_every_live_provider_call_is_refused_outside_a_spend_ledger(monkeypatch):
    from utils import tavily_client

    client = FakeClient('{"score": 82, "rationale": "ok"}')
    searches = []
    monkeypatch.setattr(openai_client, "_client", client)
    monkeypatch.setattr(tavily_client, "_client", SimpleNamespace(search=lambda **kwargs: searches.append(kwargs)))

    openai_client.chat("system", "user")
    openai_client.chat_json("system", "user")
    assert openai_client.chat_structured("system", "user", SampleResponse) is None
    assert openai_client.chat_vision_structured("system", "user", [{"jpeg_base64": ""}], SampleResponse) is None
    assert tavily_client.search_with_status("query").status == "unavailable"
    assert client.completions.kwargs is None
    assert searches == []


def test_structured_call_sends_strict_schema_and_validates_response():
    client = FakeClient('{"score": 82, "rationale": "Supported by evidence."}')
    with patch.object(openai_client, "_client", client), track_evaluation_usage(_usage()):
        result = openai_client.chat_structured("system", "user", SampleResponse)

    assert isinstance(result, SampleResponse)
    assert result.score == 82
    response_format = client.completions.kwargs["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True


def test_structured_call_rejects_out_of_range_or_extra_fields():
    client = FakeClient('{"score": 120, "rationale": "Unsupported.", "extra": true}')
    with patch.object(openai_client, "_client", client), track_evaluation_usage(_usage()):
        result = openai_client.chat_structured("system", "user", SampleResponse)

    assert result is None


def test_vision_call_sends_bounded_low_detail_images_and_validates_page_provenance():
    from agents.contracts import VisualPageObservationsResponse
    import base64

    jpeg = base64.b64encode(b"\xff\xd8\xfffixture").decode("ascii")
    client = FakeClient('{"observations":[{"page_number":3,"observation":"Revenue chart shows a rising line; units are not legible."}]}')
    with patch.object(openai_client, "_client", client), track_evaluation_usage(_usage()):
        result = openai_client.chat_vision_structured(
            "Describe only what is visible.", "Selected page: 3", [{"page_number": 3, "jpeg_base64": jpeg}],
            VisualPageObservationsResponse,
        )

    assert result is not None
    assert result.observations[0].page_number == 3
    image_part = client.completions.kwargs["messages"][1]["content"][1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["detail"] == "high"
    assert client.completions.kwargs["response_format"]["json_schema"]["strict"] is True


def test_calls_send_only_arguments_the_model_accepts(monkeypatch):
    """Newer models reject temperature, and spend the reply on reasoning, unless reasoning is off."""
    client = FakeClient('{"score": 82, "rationale": "ok"}')
    monkeypatch.setattr(openai_client, "_client", client)

    monkeypatch.setattr(openai_client, "MODEL", "gpt-6-luna")
    with track_evaluation_usage(_usage()):
        openai_client.chat("system", "user", temperature=0.3)
        assert client.completions.kwargs["reasoning_effort"] == "none"
        assert client.completions.kwargs["temperature"] == 0.3
        openai_client.chat_structured("system", "user", SampleResponse)
        assert client.completions.kwargs["reasoning_effort"] == "none"

    monkeypatch.setattr(openai_client, "MODEL", "gemini-3.5-flash-lite")
    with track_evaluation_usage(_usage()):
        openai_client.chat("system", "user")
    assert client.completions.kwargs["reasoning_effort"] == "minimal"

    monkeypatch.setattr(openai_client, "MODEL", "gpt-4.1")
    with track_evaluation_usage(_usage()):
        openai_client.chat("system", "user")
    assert "reasoning_effort" not in client.completions.kwargs


def test_gemini_key_selects_its_endpoint_model_and_prices():
    """A fresh process, because the client is built once at import."""
    import os
    import subprocess
    import sys

    script = (
        "from utils import openai_client as c; from utils.provider_usage import EvaluationUsage as U; from decimal import Decimal; "
        "u = U(reservation_usd=Decimal('1'), search_pricing_required=False); "
        "print(c.MODEL, c._client.base_url, c._client.api_key, u.input_price_per_million, u.output_price_per_million)"
    )
    env = {
        **os.environ, "GEMINI_API_KEY": "gemini-key", "OPENAI_API_KEY": "openai-key", "GEMINI_MODEL": "",
        "VC_BRAIN_GEMINI_INPUT_USD_PER_1M": "0.30", "VC_BRAIN_GEMINI_OUTPUT_USD_PER_1M": "2.50",
        "VC_BRAIN_OPENAI_INPUT_USD_PER_1M": "9", "VC_BRAIN_OPENAI_OUTPUT_USD_PER_1M": "9",
    }
    result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True)
    assert result.stdout.split() == [
        "gemini-3.5-flash-lite", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-key", "0.30", "2.50",
    ]


def test_thinking_tokens_reported_only_in_the_total_are_charged():
    usage = _usage()
    usage.record_model_response(SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=170),
    ))
    assert usage.completion_tokens == 70
    assert usage.model_cost_estimate_usd == Decimal("170") / Decimal("1000000")


class BusyCompletions(FakeCompletions):
    """Fails with each status in turn, then answers."""

    def __init__(self, *statuses: int):
        super().__init__('{"score": 82, "rationale": "ok"}')
        self.statuses, self.calls = list(statuses), 0

    def create(self, **kwargs):
        self.calls += 1
        if self.statuses:
            error = RuntimeError("provider error")
            error.status_code = self.statuses.pop(0)
            raise error
        answer = super().create(**kwargs)
        answer.usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return answer


@pytest.mark.parametrize(("statuses", "calls", "answered", "uncertain"), [
    ((503, 429), 3, True, False),       # busy, then free
    ((503,) * 9, 4, False, False),      # busy throughout: no answer, and nothing to bill
    ((500,), 1, False, True),           # may have run: never repeated
])
def test_a_busy_provider_is_asked_again(monkeypatch, statuses, calls, answered, uncertain):
    completions = BusyCompletions(*statuses)
    monkeypatch.setattr(openai_client, "_client", SimpleNamespace(chat=SimpleNamespace(completions=completions)))
    monkeypatch.setattr(openai_client.time, "sleep", lambda _: None)
    usage = _usage()
    with track_evaluation_usage(usage):
        answer = openai_client.chat_structured("system", "user", SampleResponse)
    assert (completions.calls, answer is not None, usage.uncertain_outcome) == (calls, answered, uncertain)
    assert usage.provider_calls == 1
