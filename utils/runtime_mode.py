"""Per-execution mode used to keep synthetic demos away from live providers."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator


_MODE: ContextVar[str] = ContextVar("vc_brain_runtime_mode", default="live")


def current_mode() -> str:
    return _MODE.get()


@contextmanager
def use_runtime_mode(mode: str) -> Iterator[None]:
    if mode not in {"live", "synthetic_demo"}:
        raise ValueError("mode must be 'live' or 'synthetic_demo'")
    token = _MODE.set(mode)
    try:
        yield
    finally:
        _MODE.reset(token)
