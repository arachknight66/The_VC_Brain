"""Thin wrapper around the model provider used by every agent.

GEMINI_API_KEY selects Google Gemini through its OpenAI-compatible endpoint.
Otherwise OPENAI_API_KEY selects OpenAI. If neither is set (or a call fails), falls back to a
deterministic stub response so the pipeline still runs end-to-end
without erroring or costing money.

A live call is refused unless it runs inside ``track_evaluation_usage``, so no
caller can spend money that the budget does not see.
"""
from __future__ import annotations

import json
import base64
import logging
import os
import random
import re
import time

from pydantic import BaseModel, ValidationError
from utils.provider_usage import (
    MAX_COMPLETION_TOKENS,
    ProviderBudgetExceeded,
    active_provider,
    current_usage,
    require_usage,
)
from utils.runtime_mode import current_mode

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
PROVIDER = active_provider()
if PROVIDER == "gemini":
    MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"
else:
    MODEL = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-6-luna"


def _sampling(temperature: float) -> dict:
    """Sampling arguments that the configured model accepts.

    Models after GPT-4 reason by default. They then reject ``temperature``, and
    their hidden reasoning tokens use up the small completion limit. Reasoning
    stays off so that a call costs and behaves as the spend ledger expects.
    OPENAI_MODEL must name a model that accepts reasoning effort "none".

    Gemini cannot turn thinking off. GEMINI_MODEL must accept "minimal".
    """
    if MODEL.startswith("gemini-"):
        return {"temperature": temperature, "reasoning_effort": "minimal"}
    if MODEL.startswith("gpt-4"):
        return {"temperature": temperature}
    return {"temperature": temperature, "reasoning_effort": "none"}


_api_key = os.environ.get("GEMINI_API_KEY" if PROVIDER == "gemini" else "OPENAI_API_KEY", "").strip()
_client = None


def _configured_timeout() -> float:
    try:
        configured = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "25"))
    except (TypeError, ValueError):
        configured = 25.0
    return max(2.0, min(90.0, configured))


if _api_key and OpenAI is not None:
    # No hidden SDK retries: the durable job layer owns bounded retries.
    _client = OpenAI(
        api_key=_api_key,
        base_url=GEMINI_BASE_URL if PROVIDER == "gemini" else None,
        timeout=_configured_timeout(),
        max_retries=0,
    )


def is_live() -> bool:
    return _client is not None


# The provider turned the request away without running or billing it: too many
# requests, or no capacity. Any other failure may have reached the model, so it is
# never repeated and its cost stays uncertain.
_TURNED_AWAY = {429, 503}
_RETRY_DELAYS_SECONDS = (2.0, 4.0, 8.0)
# A person may be waiting on this call, and the web app gives up after 45 seconds.
_RETRY_WINDOW_SECONDS = 20.0


def _turned_away(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) in _TURNED_AWAY


def _complete(**request):
    """Send one completion, and ask again while the provider is too busy to take it."""
    started = time.monotonic()
    for delay in (*_RETRY_DELAYS_SECONDS, None):
        try:
            return _client.chat.completions.create(model=MODEL, max_completion_tokens=MAX_COMPLETION_TOKENS, **request)
        except Exception as exc:
            waited = time.monotonic() - started
            if delay is None or not _turned_away(exc) or waited + delay > _RETRY_WINDOW_SECONDS:
                raise
            logger.info("Model provider is busy; trying again in %.0f s", delay)
            time.sleep(delay * random.uniform(1.0, 1.25))


def chat(system_prompt: str, user_prompt: str, *, json_mode: bool = False, temperature: float = 0.4) -> str:
    """Single-turn chat completion. Returns raw text content.

    On any failure (no key, network error, API error), returns a stub
    string rather than raising, so a demo run never hard-fails on a
    missing key or a transient API error.
    """
    if _client is None or current_mode() == "synthetic_demo":
        return _stub_response(system_prompt, user_prompt, json_mode)

    try:
        started = time.monotonic()
        usage = require_usage()
        system_prompt, user_prompt = usage.bound_prompt(system_prompt, user_prompt)
        usage.reserve_model_call(len(system_prompt) + len(user_prompt))
        kwargs = {}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        response = _complete(
            **_sampling(temperature),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            **kwargs,
        )
        usage.record_model_response(response, latency_seconds=time.monotonic() - started)
        return response.choices[0].message.content or ""
    except ProviderBudgetExceeded as exc:
        logger.warning("Model call held by evaluation budget (%s)", exc.__class__.__name__)
        return _stub_response(system_prompt, user_prompt, json_mode)
    except Exception as exc:  # noqa: BLE001 - provider outages become explicit partial results
        usage = current_usage()
        if usage and not _turned_away(exc):
            usage.uncertain_outcome = True
        logger.warning("Model call failed (%s)", exc.__class__.__name__)
        return _stub_response(system_prompt, user_prompt, json_mode)


def chat_json(system_prompt: str, user_prompt: str, *, temperature: float = 0.4) -> dict:
    """Chat completion that guarantees a parsed dict back, even on failure."""
    raw = chat(system_prompt, user_prompt, json_mode=True, temperature=temperature)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.warning("Failed to parse JSON from model output; returning empty dict")
        return {}


def chat_structured(
    system_prompt: str,
    user_prompt: str,
    response_model: type[BaseModel],
    *,
    temperature: float = 0.4,
) -> BaseModel | None:
    """Request strict JSON Schema output and validate it before returning."""
    if _client is None or current_mode() == "synthetic_demo":
        return None
    schema_name = re.sub(r"[^a-zA-Z0-9_-]", "_", response_model.__name__)[:64] or "response"
    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": schema_name,
            "strict": True,
            "schema": response_model.model_json_schema(),
        },
    }
    try:
        started = time.monotonic()
        usage = require_usage()
        system_prompt, user_prompt = usage.bound_prompt(system_prompt, user_prompt)
        usage.reserve_model_call(len(system_prompt) + len(user_prompt))
        response = _complete(
            **_sampling(temperature),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format=response_format,
        )
        usage.record_model_response(response, latency_seconds=time.monotonic() - started)
        message = response.choices[0].message
        if getattr(message, "refusal", None):
            logger.warning("Model refused structured response for schema %s", schema_name)
            return None
        content = message.content
        if not content:
            return None
        return response_model.model_validate_json(content, strict=True)
    except ProviderBudgetExceeded as exc:
        logger.warning("Structured output held by evaluation budget (%s)", exc.__class__.__name__)
        return None
    except (ValidationError, ValueError, TypeError, IndexError, AttributeError) as exc:
        logger.warning("Model structured response failed schema validation (%s)", exc.__class__.__name__)
        return None
    except Exception as exc:  # noqa: BLE001 - provider failure becomes an explicit unavailable result
        usage = current_usage()
        if usage and not _turned_away(exc):
            usage.uncertain_outcome = True
        logger.warning("Model structured call failed (%s)", exc.__class__.__name__)
        return None


def chat_vision_structured(
    system_prompt: str,
    user_prompt: str,
    images: list[dict],
    response_model: type[BaseModel],
) -> BaseModel | None:
    """Analyze bounded, in-memory page images with the same spend ledger."""
    if _client is None or current_mode() == "synthetic_demo" or not 1 <= len(images) <= 5:
        return None
    schema_name = re.sub(r"[^a-zA-Z0-9_-]", "_", response_model.__name__)[:64] or "response"
    response_format = {"type": "json_schema", "json_schema": {
        "name": schema_name, "strict": True, "schema": response_model.model_json_schema(),
    }}
    usage = current_usage()
    try:
        usage = require_usage()
        system_prompt, user_prompt = usage.bound_prompt(system_prompt, user_prompt)
        usage.reserve_vision_call(len(system_prompt) + len(user_prompt), len(images))
        content: list[dict] = [{"type": "text", "text": user_prompt}]
        for page in images:
            encoded = page.get("jpeg_base64")
            if not isinstance(encoded, str):
                return None
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) > 600_000 or not raw.startswith(b"\xff\xd8\xff"):
                return None
            content.append({"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + encoded, "detail": "high",
            }})
        started = time.monotonic()
        response = _complete(
            **_sampling(0),
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": content}],
            response_format=response_format,
        )
        usage.record_model_response(response, latency_seconds=time.monotonic() - started)
        message = response.choices[0].message
        if getattr(message, "refusal", None) or not message.content:
            return None
        return response_model.model_validate_json(message.content, strict=True)
    except ProviderBudgetExceeded as exc:
        logger.warning("Vision analysis held by evaluation budget (%s)", exc.__class__.__name__)
        return None
    except (ValidationError, ValueError, TypeError, IndexError, AttributeError) as exc:
        logger.warning("Vision output failed schema validation (%s)", exc.__class__.__name__)
        return None
    except Exception as exc:  # noqa: BLE001 - never turn provider failure into an invented visual result
        if usage and not _turned_away(exc):
            usage.uncertain_outcome = True
        logger.warning("Vision provider failed (%s)", exc.__class__.__name__)
        return None


def _stub_response(system_prompt: str, user_prompt: str, json_mode: bool) -> str:
    """Deterministic offline fallback used when no model API key is configured."""
    if json_mode:
        return json.dumps({
            "_stub": True,
            "note": "no model API key configured; this is a deterministic placeholder response.",
        })
    return (
        "[stub response - no model API key configured] "
        "This is a placeholder generated without a live LLM call."
    )
