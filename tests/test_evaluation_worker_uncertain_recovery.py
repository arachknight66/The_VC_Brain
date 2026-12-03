from __future__ import annotations

from decimal import Decimal

import pytest
import agents.pipeline as pipeline
import api.worker as worker
from memory.models import FounderRecord
from utils.provider_usage import current_usage
from utils import openai_client, tavily_client
import api.jobs as jobs_module


class FakeJobs:
    def __init__(self):
        record = FounderRecord("Ada Founder", "Signal Works", "inbound")
        checkpoint = worker._snapshot(record)
        self.work = {
            "evaluation_id": "evaluation-1",
            "input": {
                "founder_name": record.name, "company_name": record.company_name,
                "deck_text": "private deck", "sector": "climate", "stage": "seed",
                "geography": "global",
            },
            "previous_result": None,
            "stages": {
                "thesis_gate": {"status": "succeeded", "checkpoint": checkpoint},
                "entity_resolution": {"status": "succeeded", "checkpoint": checkpoint},
            },
        }
        self.checkpoints = []
        self.retry_calls = []
        self.settlements = []
        self.persisted = []

    def heartbeat(self, *_args, **_kwargs):
        return None

    def load_evaluation_work(self, _lease):
        return self.work

    def reserve_evaluation_budget(self, _lease, amount):
        self.reserved_amount = amount
        return True

    def checkpoint(self, _lease, stage_key, status, checkpoint, **kwargs):
        self.checkpoints.append((stage_key, status, checkpoint, kwargs))

    def settle_evaluation_usage(self, lease, usage):
        self.settlements.append((lease, usage))

    def retry_later(self, lease, **kwargs):
        self.retry_calls.append((lease, kwargs))
        return True

    def finish(self, lease, status, **kwargs):
        self.finished = (lease, status, kwargs)


def _prepare_evaluation_worker(monkeypatch, run_pipeline):
    jobs = FakeJobs()
    monkeypatch.setenv("VC_BRAIN_OPENAI_INPUT_USD_PER_1M", "1")
    monkeypatch.setenv("VC_BRAIN_OPENAI_OUTPUT_USD_PER_1M", "1")
    monkeypatch.setattr(worker, "_reservation_amount", lambda: Decimal("1"))
    monkeypatch.setattr(openai_client, "is_live", lambda: True)
    monkeypatch.setattr(tavily_client, "is_live", lambda: False)
    monkeypatch.setattr(worker, "persist_evaluation_result", lambda **kwargs: jobs.persisted.append(kwargs))
    monkeypatch.setattr(pipeline, "run_pipeline", run_pipeline)
    lease = jobs_module.JobLease(
        "job-1", "org-1", "evaluation", {"evaluation_id": "evaluation-1"},
        "worker-1", 1, 1, "user-1",
    )
    return jobs, lease


def test_worker_pauses_after_provider_activity_instead_of_automatically_retrying(monkeypatch):
    def fail_after_provider_request(_record, _store, *, checkpoint, **_kwargs):
        checkpoint("market_axis", "running", _record, None)
        usage = current_usage()
        assert usage is not None
        usage.provider_calls = 1
        usage.maximum_reserved_usd = Decimal("0.05")
        raise RuntimeError("stage failed after provider response")

    jobs, lease = _prepare_evaluation_worker(monkeypatch, fail_after_provider_request)

    worker.process_evaluation(lease, jobs)

    assert jobs.retry_calls == []
    assert jobs.persisted[0]["job_status"] == "awaiting_review"
    assert jobs.persisted[0]["failure_code"] == "provider_outcome_uncertain"
    assert jobs.persisted[0]["usage"].uncertain_outcome is True


def test_worker_settles_zero_usage_before_safely_scheduling_pre_provider_retry(monkeypatch):
    def fail_before_provider_request(_record, _store, *, checkpoint, **_kwargs):
        checkpoint("market_axis", "running", _record, None)
        raise RuntimeError("local stage preparation failed")

    jobs, lease = _prepare_evaluation_worker(monkeypatch, fail_before_provider_request)

    worker.process_evaluation(lease, jobs)

    assert jobs.persisted == []
    assert len(jobs.settlements) == 1
    assert jobs.settlements[0][1].provider_calls == 0
    assert len(jobs.retry_calls) == 1


def test_worker_retries_after_known_provider_stage_checkpoint(monkeypatch):
    def fail_after_completed_stage(_record, _store, *, checkpoint, **_kwargs):
        usage = current_usage()
        assert usage is not None
        usage.provider_calls = 1
        usage.maximum_reserved_usd = Decimal("0.05")
        checkpoint("market_axis", "succeeded", _record, None)
        checkpoint("trust_score", "running", _record, None)
        raise RuntimeError("next stage failed before a provider call")

    jobs, lease = _prepare_evaluation_worker(monkeypatch, fail_after_completed_stage)

    worker.process_evaluation(lease, jobs)

    assert jobs.persisted == []
    assert jobs.settlements[0][1].provider_calls == 1
    assert jobs.settlements[0][1].uncertain_outcome is False
    assert len(jobs.retry_calls) == 1


@pytest.mark.parametrize("uncertainty_field", ["uncertain_outcome", "unmetered_calls"])
def test_worker_pauses_for_provider_uncertainty_even_without_call_counter(monkeypatch, uncertainty_field):
    def fail_with_provider_uncertainty(_record, _store, *, checkpoint, **_kwargs):
        checkpoint("market_axis", "running", _record, None)
        usage = current_usage()
        assert usage is not None
        setattr(usage, uncertainty_field, True if uncertainty_field == "uncertain_outcome" else 1)
        raise RuntimeError("provider outcome cannot be measured")

    jobs, lease = _prepare_evaluation_worker(monkeypatch, fail_with_provider_uncertainty)

    worker.process_evaluation(lease, jobs)

    assert jobs.retry_calls == []
    assert jobs.persisted[0]["job_status"] == "awaiting_review"
    assert jobs.persisted[0]["usage"].uncertain_outcome is True
