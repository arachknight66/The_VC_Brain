import pytest

from scripts import job_queue_capacity_benchmark as benchmark


def test_workload_limits_require_confirmed_disposable_local_benchmark_database():
    benchmark.validate_target(
        database_url="postgresql://vc_runtime:secret@127.0.0.1:5544/vcbrain_benchmark",
        organization_id="org:queue-benchmark",
        actor_user_id="user:bench@example.invalid",
        jobs=1000,
        workers=8,
        provider_latency_ms=25,
        confirm_disposable=True,
    )

    with pytest.raises(ValueError, match="disposable"):
        benchmark.validate_target(
            database_url="postgresql://vc_runtime:secret@127.0.0.1:5544/vcbrain",
            organization_id="org:queue-benchmark",
            actor_user_id="user:bench@example.invalid",
            jobs=1000,
            workers=8,
            provider_latency_ms=25,
            confirm_disposable=True,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"database_url": "postgresql://user:pass@db.example/vcbrain_benchmark"},
        {"organization_id": "customer-org"},
        {"jobs": 0},
        {"jobs": 10_001},
        {"workers": 0},
        {"workers": 101},
        {"provider_latency_ms": -1},
        {"provider_latency_ms": 30_001},
        {"confirm_disposable": False},
    ],
)
def test_workload_rejects_unsafe_or_unbounded_arguments(overrides):
    kwargs = {
        "database_url": "postgresql://vc_runtime:secret@localhost:5544/vcbrain_benchmark",
        "organization_id": "org:queue-benchmark",
        "actor_user_id": "user:bench@example.invalid",
        "jobs": 1000,
        "workers": 8,
        "provider_latency_ms": 25,
        "confirm_disposable": True,
    }
    kwargs.update(overrides)
    with pytest.raises(ValueError):
        benchmark.validate_target(**kwargs)


def test_percentile_summary_handles_empty_and_nonempty_samples():
    assert benchmark.percentile_summary([]) == {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0}
    assert benchmark.percentile_summary([10, 20, 30, 40]) == {
        "p50_ms": 25.0,
        "p95_ms": 38.5,
        "p99_ms": 39.7,
    }


def test_summary_reports_queue_and_mock_provider_latency_separately():
    report = benchmark.build_report(
        requested_jobs=1000,
        succeeded_jobs=998,
        failed_jobs=2,
        worker_count=8,
        provider_latency_ms=25,
        enqueue_seconds=1.0,
        worker_seconds=5.0,
        queue_wait_samples_ms=[100, 200, 300],
        job_elapsed_samples_ms=[50, 60, 70],
    )
    assert report["scope"] == "synthetic_queue_jobs_with_mocked_provider_latency"
    assert report["provider_calls"] == 0
    assert report["mock_provider_total_seconds"] == 25.0
    assert report["succeeded_jobs"] == 998
    assert report["failed_jobs"] == 2
    assert report["queue_wait"]["p95_ms"] == 290.0


def test_incomplete_benchmark_result_is_not_treated_as_success():
    assert benchmark.benchmark_complete(
        {
            "requested_jobs": 1000,
            "succeeded_jobs": 1000,
            "failed_jobs": 0,
            "all_jobs_finished": True,
        }
    )
    assert not benchmark.benchmark_complete(
        {
            "requested_jobs": 1000,
            "succeeded_jobs": 998,
            "failed_jobs": 2,
            "all_jobs_finished": True,
        }
    )
    assert not benchmark.benchmark_complete(
        {
            "requested_jobs": 1000,
            "succeeded_jobs": 900,
            "failed_jobs": 0,
            "all_jobs_finished": False,
        }
    )
