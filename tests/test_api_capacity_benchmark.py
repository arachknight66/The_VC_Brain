from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from api.identity import verify_identity_assertion


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "api_capacity_benchmark.py"
SPEC = importlib.util.spec_from_file_location("api_capacity_benchmark", SCRIPT)
benchmark = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(benchmark)


def test_generated_assertion_matches_runtime_identity_contract():
    secret = "capacity-benchmark-test-secret-at-least-32-bytes"
    token = benchmark.create_identity_assertion(
        secret=secret, user_id="user:perf", organization_id="org:perf",
        email=" Perf@Example.com ", role="admin", now=1_800_000_000,
    )

    identity = verify_identity_assertion(token, secret=secret, now=1_800_000_010)

    assert identity.user_id == "user:perf"
    assert identity.organization_id == "org:perf"
    assert identity.email == "perf@example.com"
    assert identity.role == "admin"


def test_percentiles_interpolate_and_handle_empty_samples():
    assert benchmark.percentile([0, 10, 20, 30, 40], 0.50) == 20
    assert benchmark.percentile([0, 10, 20, 30, 40], 0.95) == 38
    assert benchmark.percentile([], 0.99) == 0


@pytest.mark.parametrize("requests,concurrency", [(0, 1), (10001, 1), (1, 0), (1, 1001)])
def test_benchmark_rejects_unbounded_request_or_concurrency_values(requests, concurrency):
    with pytest.raises(ValueError):
        benchmark.validate_limits(requests, concurrency)


def test_benchmark_defaults_to_bounded_capacity_target():
    args = benchmark.build_parser().parse_args([
        "--user-id", "user:perf", "--organization-id", "org:perf", "--email", "perf@example.com",
    ])
    assert (args.requests, args.concurrency) == (1000, 250)
    assert benchmark.DATASET_SIZE_TARGET == 500_000


def test_paced_session_workload_is_bounded_and_counts_total_requests():
    benchmark.validate_limits(
        requests=1000,
        concurrency=250,
        session_count=250,
        requests_per_session=4,
        think_time_ms=2_000,
        session_start_spread_ms=5_000,
    )
    with pytest.raises(ValueError, match="total requests"):
        benchmark.validate_limits(
            requests=1000,
            concurrency=250,
            session_count=250,
            requests_per_session=41,
        )


def test_remote_benchmark_requires_https_and_explicit_opt_in():
    benchmark.validate_base_url("http://127.0.0.1:8000", allow_remote=False)
    with pytest.raises(ValueError, match="HTTPS"):
        benchmark.validate_base_url("http://staging.example.com", allow_remote=True)
    with pytest.raises(ValueError, match="--allow-remote"):
        benchmark.validate_base_url("https://staging.example.com", allow_remote=False)
    benchmark.validate_base_url("https://staging.example.com", allow_remote=True)


@pytest.mark.parametrize("base_url", [
    "https://user:password@example.com", "https://example.com/path", "https://example.com/?token=x",
    "file:///etc/passwd",
])
def test_benchmark_rejects_non_origin_targets(base_url):
    with pytest.raises(ValueError):
        benchmark.validate_base_url(base_url, allow_remote=True)
