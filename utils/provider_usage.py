"""Provider accounting and a local spend ceiling for every paid call.

Prices are operator-supplied because provider pricing changes. The worker
reserves a PostgreSQL budget before entering this context; each request must
fit inside that reservation before it is sent.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Iterator

# Gemini counts its short, unavoidable thinking against this limit too.
MAX_COMPLETION_TOKENS = 2000
MAX_PROMPT_CHARS = 24_000


class ProviderBudgetExceeded(RuntimeError):
    pass


class ProviderSpendUntracked(ProviderBudgetExceeded):
    """A paid call was attempted outside any spend ledger."""


def _price(name: str) -> Decimal | None:
    import os

    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount > 0 else None


def active_provider() -> str:
    """Name the provider that model calls go to. A Gemini key wins over an OpenAI key."""
    import os

    return "gemini" if os.getenv("GEMINI_API_KEY", "").strip() else "openai"


def _model_price(direction: str) -> Decimal | None:
    """Read the active provider's own price, never the price of the other provider."""
    return _price(f"VC_BRAIN_{active_provider().upper()}_{direction}_USD_PER_1M")


@dataclass
class EvaluationUsage:
    reservation_usd: Decimal
    input_price_per_million: Decimal | None = field(default_factory=lambda: _model_price("INPUT"))
    output_price_per_million: Decimal | None = field(default_factory=lambda: _model_price("OUTPUT"))
    tavily_price_per_query: Decimal | None = field(default_factory=lambda: _price("VC_BRAIN_TAVILY_USD_PER_SEARCH"))
    search_pricing_required: bool = True
    prompt_tokens: int = 0
    completion_tokens: int = 0
    provider_calls: int = 0
    search_queries: int = 0
    model_latency_ms: int = 0
    search_latency_ms: int = 0
    model_cost_estimate_usd: Decimal = Decimal("0")
    search_cost_estimate_usd: Decimal = Decimal("0")
    maximum_reserved_usd: Decimal = Decimal("0")
    unmetered_calls: int = 0
    uncertain_outcome: bool = False
    budget_exhausted: bool = False
    prompt_truncated: bool = False
    _held_usd: Decimal = field(default=Decimal("0"), repr=False)

    @property
    def pricing_configured(self) -> bool:
        return bool(self.input_price_per_million and self.output_price_per_million) and (
            not self.search_pricing_required or self.tavily_price_per_query is not None
        )

    def bound_prompt(self, system_prompt: str, user_prompt: str) -> tuple[str, str]:
        available = max(0, MAX_PROMPT_CHARS - len(system_prompt))
        if len(user_prompt) <= available:
            return system_prompt, user_prompt
        self.prompt_truncated = True
        return system_prompt, user_prompt[:available]

    def reserve_model_call(self, prompt_characters: int) -> None:
        if not self.pricing_configured:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("Provider unit prices are not configured")
        assert self.input_price_per_million is not None
        assert self.output_price_per_million is not None
        # Two tokens per input character is deliberately conservative for the
        # bounded prompt. The completion token limit is enforced in the SDK call.
        max_input_tokens = prompt_characters * 2 + 128
        upper_bound = (
            Decimal(max_input_tokens) * self.input_price_per_million
            + Decimal(MAX_COMPLETION_TOKENS) * self.output_price_per_million
        ) / Decimal(1_000_000)
        if self.maximum_reserved_usd + upper_bound > self.reservation_usd:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("This model request would exceed the reserved evaluation budget")
        self._hold(upper_bound)
        self.provider_calls += 1

    def reserve_vision_call(self, prompt_characters: int, image_count: int) -> None:
        """Reserve a conservative allowance for high-detail page images."""
        if not isinstance(image_count, int) or not 1 <= image_count <= 5:
            raise ProviderBudgetExceeded("Vision requests must contain between one and five images")
        if not self.pricing_configured:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("Provider unit prices are not configured")
        assert self.input_price_per_million is not None
        assert self.output_price_per_million is not None
        # 4,096 tokens per image is a conservative high-detail allowance for
        # a page rendered at no more than 1,600 px on its longest side.
        max_input_tokens = prompt_characters * 2 + 128 + image_count * 4096
        upper_bound = (
            Decimal(max_input_tokens) * self.input_price_per_million
            + Decimal(MAX_COMPLETION_TOKENS) * self.output_price_per_million
        ) / Decimal(1_000_000)
        if self.maximum_reserved_usd + upper_bound > self.reservation_usd:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("This vision request would exceed the reserved evaluation budget")
        self._hold(upper_bound)
        self.provider_calls += 1

    def _hold(self, upper_bound: Decimal) -> None:
        self.maximum_reserved_usd += upper_bound
        self._held_usd = upper_bound

    def record_model_response(self, response, *, latency_seconds: float | None = None) -> None:
        if latency_seconds is not None:
            self.model_latency_ms += max(0, round(latency_seconds * 1000))
        usage = getattr(response, "usage", None)
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None)
        if not isinstance(prompt, int) or not isinstance(completion, int):
            self.unmetered_calls += 1
            return
        total = getattr(usage, "total_tokens", None)
        if isinstance(total, int):
            # Thinking tokens are billed as output. A provider may report them
            # only in the total, so charge for whatever the total leaves over.
            completion = max(completion, total - prompt)
        self.prompt_tokens += max(0, prompt)
        self.completion_tokens += max(0, completion)
        if self.input_price_per_million is not None and self.output_price_per_million is not None:
            actual = (
                Decimal(prompt) * self.input_price_per_million
                + Decimal(completion) * self.output_price_per_million
            ) / Decimal(1_000_000)
            self.model_cost_estimate_usd += actual
            # The receipt is in, so hold what the call cost instead of its worst
            # case. Known cost plus the next worst case still cannot pass the
            # reservation, and long evaluations no longer stop early.
            self.maximum_reserved_usd += actual - self._held_usd
            self._held_usd = Decimal("0")

    def reserve_search(self) -> None:
        if self.tavily_price_per_query is None:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("Search provider unit price is not configured")
        upper_bound = self.tavily_price_per_query
        if self.maximum_reserved_usd + upper_bound > self.reservation_usd:
            self.budget_exhausted = True
            raise ProviderBudgetExceeded("This search would exceed the reserved evaluation budget")
        self.maximum_reserved_usd += upper_bound
        self.search_queries += 1
        # Tavily is metered per query by the operator-supplied unit price.
        self.search_cost_estimate_usd += upper_bound

    def record_search_latency(self, latency_seconds: float) -> None:
        self.search_latency_ms += max(0, round(latency_seconds * 1000))

    @property
    def actual_cost_estimate_usd(self) -> Decimal:
        return self.model_cost_estimate_usd + self.search_cost_estimate_usd

    @property
    def settlement_usd(self) -> Decimal:
        if self.uncertain_outcome or self.unmetered_calls:
            return self.reservation_usd
        # Keep actual estimated provider cost even if configured rates prove
        # low; future reservations then see the overage instead of hiding it.
        return self.actual_cost_estimate_usd

    def to_dict(self) -> dict:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "provider_calls": self.provider_calls,
            "search_queries": self.search_queries,
            "model_latency_ms": self.model_latency_ms,
            "search_latency_ms": self.search_latency_ms,
            "reserved_usd": str(self.reservation_usd),
            "maximum_reserved_usd": str(self.maximum_reserved_usd),
            "actual_cost_estimate_usd": str(self.actual_cost_estimate_usd),
            "settlement_usd": str(self.settlement_usd),
            "uncertain_outcome": self.uncertain_outcome,
            "unmetered_calls": self.unmetered_calls,
            "budget_exhausted": self.budget_exhausted,
            "prompt_truncated": self.prompt_truncated,
        }


_current: ContextVar[EvaluationUsage | None] = ContextVar("vc_brain_evaluation_usage", default=None)


def current_usage() -> EvaluationUsage | None:
    return _current.get()


def require_usage() -> EvaluationUsage:
    """Return the ledger for a paid call, or refuse the call when there is none."""
    usage = _current.get()
    if usage is None:
        raise ProviderSpendUntracked("Paid provider calls need a spend reservation")
    return usage


@contextmanager
def track_evaluation_usage(usage: EvaluationUsage) -> Iterator[EvaluationUsage]:
    token: Token[EvaluationUsage | None] = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)
