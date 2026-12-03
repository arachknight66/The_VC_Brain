#!/usr/bin/env python3
"""Read-only async capacity benchmark for the tenant-scoped company search API."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit


MAX_REQUESTS = 10_000
MAX_CONCURRENCY = 1_000
MAX_SESSIONS = 1_000
MAX_REQUESTS_PER_SESSION = 100
MAX_THINK_TIME_MS = 60_000
MAX_SESSION_START_SPREAD_MS = 60_000
DATASET_SIZE_TARGET = 500_000


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_identity_assertion(
    *, secret: str, user_id: str, organization_id: str, email: str,
    role: str = "admin", now: int | None = None,
) -> str:
    """Create a 110-second HS256 assertion matching api.identity's claim contract."""
    repository_root = str(Path(__file__).resolve().parents[1])
    if repository_root not in sys.path:
        sys.path.insert(0, repository_root)
    from api.identity import ALLOWED_ROLES, AUDIENCE, ISSUER, _ID_PATTERN

    if len(secret.encode("utf-8")) < 32:
        raise ValueError("identity secret must be at least 32 bytes")
    if not _ID_PATTERN.fullmatch(user_id) or not _ID_PATTERN.fullmatch(organization_id):
        raise ValueError("user and organization IDs must match the API identity format")
    if not email or len(email) > 320 or "@" not in email:
        raise ValueError("a valid identity email is required")
    if role not in ALLOWED_ROLES:
        raise ValueError("role must be admin, member, or viewer")
    issued_at = int(time.time()) if now is None else int(now)
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = {
        "iss": ISSUER, "aud": AUDIENCE, "sub": user_id, "org_id": organization_id,
        "role": role, "email": email.strip().lower(), "iat": issued_at,
        "exp": issued_at + 110, "jti": str(uuid.uuid4()),
    }
    payload = _b64url(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}"
    signature = hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url(signature)}"


def validate_limits(
    requests: int,
    concurrency: int,
    *,
    session_count: int = 0,
    requests_per_session: int = 4,
    think_time_ms: int = 2_000,
    session_start_spread_ms: int = 5_000,
) -> None:
    if not 1 <= requests <= MAX_REQUESTS:
        raise ValueError(f"requests must be between 1 and {MAX_REQUESTS}")
    if not 1 <= concurrency <= MAX_CONCURRENCY:
        raise ValueError(f"concurrency must be between 1 and {MAX_CONCURRENCY}")
    if not 0 <= session_count <= MAX_SESSIONS:
        raise ValueError(f"session count must be between 0 and {MAX_SESSIONS}")
    if not 1 <= requests_per_session <= MAX_REQUESTS_PER_SESSION:
        raise ValueError(f"requests per session must be between 1 and {MAX_REQUESTS_PER_SESSION}")
    if session_count and session_count * requests_per_session > MAX_REQUESTS:
        raise ValueError(f"session workload must not exceed {MAX_REQUESTS} total requests")
    if not 0 <= think_time_ms <= MAX_THINK_TIME_MS:
        raise ValueError(f"think time must be between 0 and {MAX_THINK_TIME_MS} ms")
    if not 0 <= session_start_spread_ms <= MAX_SESSION_START_SPREAD_MS:
        raise ValueError(f"session start spread must be between 0 and {MAX_SESSION_START_SPREAD_MS} ms")


def validate_base_url(base_url: str, *, allow_remote: bool) -> None:
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("base URL must be an http(s) origin without embedded credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("base URL must be an origin without a path, query, or fragment")
    if parsed.hostname.lower() in {"localhost", "127.0.0.1", "::1"}:
        return
    if parsed.scheme != "https":
        raise ValueError("remote benchmark targets must use HTTPS")
    if not allow_remote:
        raise ValueError("remote targets require the explicit --allow-remote flag")


def percentile(samples_ms: Sequence[float], quantile: float) -> float:
    if not samples_ms:
        return 0.0
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between 0 and 1")
    ordered = sorted(samples_ms)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


async def run_benchmark(args: argparse.Namespace) -> dict:
    import httpx

    validate_limits(
        args.requests,
        args.concurrency,
        session_count=args.session_count,
        requests_per_session=args.requests_per_session,
        think_time_ms=args.think_time_ms,
        session_start_spread_ms=args.session_start_spread_ms,
    )
    validate_base_url(args.base_url, allow_remote=args.allow_remote)
    secret = args.secret or os.getenv("VC_BRAIN_INTERNAL_JWT_SECRET", "")
    if not secret:
        raise ValueError("set VC_BRAIN_INTERNAL_JWT_SECRET or pass --secret")
    endpoint = args.base_url.rstrip("/") + "/api/v1/companies/search"
    semaphore = asyncio.Semaphore(args.concurrency)
    timings: list[float] = []
    statuses: dict[str, int] = {}
    errors = 0
    request_count = args.session_count * args.requests_per_session if args.session_count else args.requests
    started = time.perf_counter()

    async with httpx.AsyncClient(
        timeout=args.timeout,
        limits=httpx.Limits(max_connections=args.concurrency, max_keepalive_connections=args.concurrency),
    ) as client:
        async def one_request() -> None:
            nonlocal errors
            async with semaphore:
                try:
                    token = create_identity_assertion(
                        secret=secret, user_id=args.user_id, organization_id=args.organization_id,
                        email=args.email, role=args.role,
                    )
                    request_started = time.perf_counter()
                    response = await client.get(
                        endpoint, params={"limit": 100, "q": args.query},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    timings.append((time.perf_counter() - request_started) * 1000)
                    label = str(response.status_code)
                    statuses[label] = statuses.get(label, 0) + 1
                    if response.is_error:
                        errors += 1
                except httpx.HTTPError as exc:
                    timings.append((time.perf_counter() - request_started) * 1000)
                    label = f"transport:{type(exc).__name__}"
                    statuses[label] = statuses.get(label, 0) + 1
                    errors += 1

        if args.session_count:
            async def one_session(session_index: int) -> None:
                if args.session_start_spread_ms and args.session_count > 1:
                    offset = args.session_start_spread_ms * session_index / (args.session_count - 1)
                    await asyncio.sleep(offset / 1000)
                for request_index in range(args.requests_per_session):
                    await one_request()
                    if request_index + 1 < args.requests_per_session and args.think_time_ms:
                        await asyncio.sleep(args.think_time_ms / 1000)

            await asyncio.gather(*(one_session(index) for index in range(args.session_count)))
        else:
            await asyncio.gather(*(one_request() for _ in range(args.requests)))

    elapsed = time.perf_counter() - started
    return {
        "endpoint": endpoint,
        "method": "GET",
        "requests": request_count,
        "concurrency": args.concurrency,
        "workload_mode": "paced_sessions" if args.session_count else "concurrent_request_burst",
        "session_count": args.session_count or None,
        "requests_per_session": args.requests_per_session if args.session_count else None,
        "think_time_ms": args.think_time_ms if args.session_count else None,
        "session_start_spread_ms": args.session_start_spread_ms if args.session_count else None,
        "elapsed_seconds": round(elapsed, 3),
        "throughput_requests_per_second": round(request_count / elapsed, 2) if elapsed else 0,
        "latency_ms": {
            "p50": round(percentile(timings, 0.50), 2),
            "p95": round(percentile(timings, 0.95), 2),
            "p99": round(percentile(timings, 0.99), 2),
        },
        "errors": errors,
        "status_counts": statuses,
        "dataset_precondition": {
            "required_company_count_target": DATASET_SIZE_TARGET,
            "dataset_must_be_preloaded": True,
            "seeded_by_benchmark": False,
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("VC_BENCH_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--allow-remote", action="store_true", help="allow HTTPS staging targets; never use this load against production")
    parser.add_argument("--secret", help="identity signing secret; prefer VC_BRAIN_INTERNAL_JWT_SECRET")
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--organization-id", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=("admin", "member", "viewer"), default="admin")
    parser.add_argument("--query", default="", help="optional company name search")
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=250)
    parser.add_argument("--session-count", type=int, default=0, help="simulate sessions that pause between requests; overrides --requests")
    parser.add_argument("--requests-per-session", type=int, default=4)
    parser.add_argument("--think-time-ms", type=int, default=2000, help="delay between requests in each simulated session")
    parser.add_argument("--session-start-spread-ms", type=int, default=5000, help="spread session starts to avoid an unrealistic synchronized thundering herd")
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser


async def _async_main(args: argparse.Namespace) -> int:
    try:
        result = await run_benchmark(args)
    except (ValueError, ImportError) as exc:
        print(f"benchmark error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["errors"] == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validate_limits(
            args.requests,
            args.concurrency,
            session_count=args.session_count,
            requests_per_session=args.requests_per_session,
            think_time_ms=args.think_time_ms,
            session_start_spread_ms=args.session_start_spread_ms,
        )
    except ValueError as exc:
        parser.error(str(exc))
    print(
        f"Warning: read-only benchmark; preload the dataset before running. "
        f"Operator prerequisite: target {DATASET_SIZE_TARGET:,} companies. No records are seeded.",
        file=sys.stderr,
    )
    return asyncio.run(_async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
