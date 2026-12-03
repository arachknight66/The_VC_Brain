"""Resumable worker stage for public-source sourcing previews."""
from __future__ import annotations

import copy
import logging
import os
import threading
from decimal import Decimal

from api.jobs import JobLease, PostgresJobRepository, StaleLeaseError
from scanners.orchestrator import run_scanners
from utils import tavily_client
from utils.provider_usage import EvaluationUsage, track_evaluation_usage

from api.sourcing_budget import PAID_SEARCH_SOURCES, _search_price

logger = logging.getLogger("vc_brain.worker")


def _heartbeat(lease: JobLease, jobs: PostgresJobRepository, stop: threading.Event, lost: threading.Event) -> None:
    while not stop.wait(15):
        try:
            jobs.heartbeat(lease, lease_seconds=60)
        except Exception as exc:  # noqa: BLE001
            logger.info("Sourcing lease ended job=%s reason=%s", lease.job_id, exc.__class__.__name__)
            lost.set()
            return


def _dedupe_signals(signals: list[dict]) -> list[dict]:
    unique: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in signals:
        key = (
            str(item.get("source", "")),
            str(item.get("external_id") or item.get("source_url") or item.get("signal_id", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def process_sourcing_preview(lease: JobLease, jobs: PostgresJobRepository | None = None) -> None:
    jobs = jobs or PostgresJobRepository()
    stop = threading.Event()
    lost = threading.Event()
    heartbeat = threading.Thread(
        target=_heartbeat, args=(lease, jobs, stop, lost),
        name=f"vc-source-heartbeat-{lease.job_id[:8]}", daemon=True,
    )
    heartbeat.start()
    usage: EvaluationUsage | None = None
    progress: dict | None = None
    try:
        payload = lease.payload
        query = str(payload.get("query", "")).strip()
        sources = list(dict.fromkeys(str(source).lower() for source in payload.get("sources", [])))
        max_results = max(1, min(int(payload.get("max_results", 8)), 25))
        progress = jobs.get_stage_checkpoint(lease, "sources") or {
            "completed_sources": [], "signals": [], "errors": {}, "had_paid_search": False,
        }
        progress = copy.deepcopy(progress)
        completed = list(dict.fromkeys(progress.get("completed_sources", [])))
        if progress.get("in_progress_source"):
            source = progress["in_progress_source"]
            failure_code = "provider_outcome_uncertain" if source in PAID_SEARCH_SOURCES else "worker_interrupted"
            jobs.complete_sourcing_preview(
                lease=lease,
                actor_user_id=lease.created_by or str(payload.get("actor_user_id", "")),
                preview_id=lease.job_id,
                signals=progress.get("signals", []),
                errors=progress.get("errors", {}),
                usage=None,
                status="awaiting_review",
                failure_code=failure_code,
                failure_detail=(
                    "A paid source request was in flight when the worker stopped. Its reserved cost remains charged; "
                    "review before explicitly retrying the scan."
                    if source in PAID_SEARCH_SOURCES else
                    "A source request was interrupted. Completed source results were preserved; review before retrying."
                ),
            )
            return

        remaining = [source for source in sources if source not in completed]
        paid_remaining = sum(source in PAID_SEARCH_SOURCES for source in remaining)
        live_paid_search = bool(paid_remaining and tavily_client.is_live())
        if live_paid_search:
            unit_price = _search_price()
            if unit_price is None:
                jobs.complete_sourcing_preview(
                    lease=lease, actor_user_id=lease.created_by or str(payload.get("actor_user_id", "")),
                    preview_id=lease.job_id, signals=progress.get("signals", []),
                    errors=progress.get("errors", {}), usage=None, status="awaiting_review",
                    failure_code="provider_budget_not_configured",
                    failure_detail="Configure a positive Tavily unit price and platform and organization spending caps before paid search can run.",
                )
                return
            reservation = unit_price * paid_remaining
            usage = EvaluationUsage(
                reservation_usd=reservation,
                tavily_price_per_query=unit_price,
                search_pricing_required=True,
            )
            if not jobs.reserve_evaluation_budget(lease, str(reservation)):
                jobs.complete_sourcing_preview(
                    lease=lease, actor_user_id=lease.created_by or str(payload.get("actor_user_id", "")),
                    preview_id=lease.job_id, signals=progress.get("signals", []),
                    errors=progress.get("errors", {}), usage=None, status="awaiting_review",
                    failure_code="budget_cap_exceeded",
                    failure_detail="Paid search did not run because platform or organization spending is disabled or a cap is exhausted.",
                )
                return

        for source in remaining:
            if lost.is_set():
                raise StaleLeaseError("Sourcing job lease was lost")
            progress["in_progress_source"] = source
            progress["had_paid_search"] = bool(progress.get("had_paid_search")) or source in PAID_SEARCH_SOURCES and tavily_client.is_live()
            progress["errors"].pop(source, None)
            jobs.checkpoint(lease, "sources", "running", progress)
            if usage is None:
                scan = run_scanners(query, [source], max_results=max_results, persist=False)
            else:
                with track_evaluation_usage(usage):
                    scan = run_scanners(query, [source], max_results=max_results, persist=False)
            result = scan.to_dict()
            progress["signals"].extend(result.get("signals", []))
            progress["errors"].update(result.get("errors", {}))
            if source not in result.get("errors", {}):
                completed.append(source)
            progress["completed_sources"] = completed
            progress.pop("in_progress_source", None)
            jobs.checkpoint(lease, "sources", "running", progress)

        if lost.is_set():
            raise StaleLeaseError("Sourcing job lease was lost")
        progress["signals"] = _dedupe_signals(progress["signals"])
        uncertain = bool(usage and (usage.uncertain_outcome or usage.unmetered_calls))
        budget_exhausted = bool(usage and usage.budget_exhausted)
        status = "awaiting_review" if uncertain or budget_exhausted else "partial" if progress["errors"] else "succeeded"
        failure_code = (
            "provider_outcome_uncertain" if uncertain else
            "search_budget_exhausted" if budget_exhausted else
            "source_unavailable" if progress["errors"] else None
        )
        failure_detail = (
            "A provider response or prior worker outcome was uncertain. Reserved spend is retained; review results before retrying."
            if uncertain else "The scan reached its reserved search budget. Completed source results were preserved."
            if budget_exhausted else "One or more requested sources were unavailable. Successful source results are ready for review."
            if progress["errors"] else None
        )
        jobs.complete_sourcing_preview(
            lease=lease,
            actor_user_id=lease.created_by or str(payload.get("actor_user_id", "")),
            preview_id=lease.job_id,
            signals=progress["signals"],
            errors=progress["errors"],
            usage=usage,
            status=status,
            failure_code=failure_code,
            failure_detail=failure_detail,
        )
    except StaleLeaseError:
        logger.info("Discarded stale sourcing result job=%s", lease.job_id)
    except Exception as exc:  # noqa: BLE001 - keep a connector failure from stopping the bounded worker
        logger.error("Sourcing worker failed job=%s error=%s", lease.job_id, exc.__class__.__name__)
        if lost.is_set():
            return
        try:
            checkpoint = progress or jobs.get_stage_checkpoint(lease, "sources") or {}
            jobs.complete_sourcing_preview(
                lease=lease,
                actor_user_id=lease.created_by or str(lease.payload.get("actor_user_id", "")),
                preview_id=lease.job_id,
                signals=checkpoint.get("signals", []),
                errors=checkpoint.get("errors", {}),
                usage=None,
                status="awaiting_review",
                failure_code="sourcing_worker_exception",
                failure_detail="The scan worker stopped unexpectedly. Completed source results were preserved; review them before retrying.",
            )
        except Exception as completion_error:  # noqa: BLE001 - lease/database outage is recovered by queue expiry
            logger.warning(
                "Could not persist sourcing recovery job=%s reason=%s",
                lease.job_id, completion_error.__class__.__name__,
            )
    finally:
        stop.set()
        heartbeat.join(timeout=1)
