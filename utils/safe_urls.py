"""Validation for externally supplied URLs that are stored or linked to."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlparse


def safe_public_http_url(value: str | None, *, max_length: int = 3000) -> str | None:
    """Return a bounded public HTTP(S) URL, or None for local/ambiguous targets.

    This does not authorize server-side fetching. Callers must continue to avoid
    fetching arbitrary URLs; DNS can change between validation and connection.
    """
    if not isinstance(value, str) or not value or len(value) > max_length:
        return None
    candidate = value.strip()
    if not candidate or any(ord(char) < 32 or ord(char) == 127 for char in candidate):
        return None
    try:
        parsed = urlparse(candidate)
        hostname = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or (port is not None and not 1 <= port <= 65535)
        or hostname == "localhost"
        or hostname.endswith((".localhost", ".local", ".internal", ".test"))
    ):
        return None
    try:
        if not ipaddress.ip_address(hostname).is_global:
            return None
    except ValueError:
        pass
    return candidate
