"""Atomic, tenant-scoped persistence for an evaluation result and its job."""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

from api.database import tenant_connection
from api.jobs import JobLease, StaleLeaseError
from agents.contracts import PROMPT_VERSION
from memory.models import FounderRecord, SourceEvidence, TrustClaim
from memory.scoring import SCORING_FORMULA_VERSION, deck_fingerprint
from utils.openai_client import MODEL
from utils.provider_usage import EvaluationUsage
from utils.safe_urls import safe_public_http_url
from utils.evidence_support import claim_contradiction_supported, claim_details_supported

_PROVENANCE = {"founder_assertion", "retrieved_observation", "inference", "human_review"}


def _safe_url(value: str | None) -> str | None:
    return safe_public_http_url(value)


def _json_record(record: FounderRecord) -> dict[str, Any]:
    """Keep extracted deck text in the private input row, not every checkpoint/result."""
    payload = record.to_dict()
    raw_inputs = dict(payload.get("raw_inputs", {}))
    payload["raw_inputs"] = raw_inputs
    deck_text = raw_inputs.pop("deck_text", None)
    raw_inputs.pop("deck_images", None)
    raw_inputs.pop("source_pages", None)
    memo = payload.get("memo")
    if isinstance(memo, dict):
        payload["memo"] = dict(memo)
        if deck_text and payload["memo"].get("problem_and_product") == deck_text:
            payload["memo"]["problem_and_product"] = "Deck text is kept in the private evaluation input, not repeated in the result record."
    return payload


def _bounded_confidence(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return max(0.0, min(number, 1.0))


def _claim_plan(claim: TrustClaim, evidence_by_id: dict[str, SourceEvidence]):
    valid_refs = []
    for reference in claim.evidence_references:
        evidence = evidence_by_id.get(reference.evidence_id)
        excerpt = reference.supporting_excerpt.strip()
        details_match = (
            claim_contradiction_supported(claim.claim_text or "", excerpt)
            if claim.contradiction_flag
            else claim_details_supported(claim.claim_text or "", excerpt)
        )
        if (not evidence or not excerpt or len(excerpt) > 4000 or excerpt not in evidence.content
                or not details_match):
            continue
        valid_refs.append((reference.evidence_id, excerpt, evidence))

    reliable = [
        item for item in valid_refs
        if item[2].provenance in {"retrieved_observation", "human_review"}
    ]
    if claim.contradiction_flag and reliable:
        status = "contradicted"
    elif claim.evidence_category == "known_verified" and reliable:
        status = "supported"
    else:
        status = "unverified"
    if any(item[2].provenance == "human_review" for item in valid_refs):
        source_kind = "human_review"
    elif reliable:
        source_kind = "retrieved_observation"
    elif valid_refs:
        source_kind = "founder_assertion"
    else:
        source_kind = "inference"
    return status, source_kind, valid_refs


def persist_evaluation_result(
    *,
    lease: JobLease,
    evaluation_id: str,
    record: FounderRecord,
    usage: EvaluationUsage | None,
    job_status: str,
    failure_code: str | None = None,
    failure_detail: str | None = None,
) -> None:
    """Persist the immutable run, normalized evidence ledger, usage, and terminal job state.

    All writes happen in one tenant transaction. The current lease is checked
    while locking the job row so an expired or cancelled worker cannot publish.
    """
    if job_status not in {"awaiting_review", "succeeded", "partial", "failed"}:
        raise ValueError("Invalid evaluation terminal state")
    with tenant_connection(lease.organization_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT status FROM vc_jobs
                   WHERE organization_id = %s AND id = %s AND status = 'running'
                     AND attempt_count = %s AND lease_owner = %s AND fencing_token = %s
                     AND lease_expires_at > now()
                   FOR UPDATE""",
                (
                    lease.organization_id, lease.job_id, lease.attempt_count,
                    lease.worker_id, lease.fencing_token,
                ),
            )
            if not cursor.fetchone():
                raise StaleLeaseError("Worker lease expired, was cancelled, or was superseded")

            cursor.execute(
                """SELECT id FROM vc_evaluations
                   WHERE organization_id = %s AND id = %s FOR UPDATE""",
                (lease.organization_id, evaluation_id),
            )
            if not cursor.fetchone():
                raise ValueError("Evaluation does not belong to this organization")

            cursor.execute(
                "DELETE FROM vc_claims WHERE organization_id = %s AND evaluation_id = %s",
                (lease.organization_id, evaluation_id),
            )
            cursor.execute(
                "DELETE FROM vc_evidence WHERE organization_id = %s AND evaluation_id = %s",
                (lease.organization_id, evaluation_id),
            )

            evidence_by_id: dict[str, SourceEvidence] = {}
            for evidence in record.source_evidence:
                if not evidence.evidence_id or evidence.evidence_id in evidence_by_id:
                    continue
                provenance = evidence.provenance if evidence.provenance in _PROVENANCE else "inference"
                bounded_content = (evidence.content or "")[:12000]
                safe_evidence = SourceEvidence(
                    evidence_id=evidence.evidence_id,
                    source=(evidence.source or "unknown")[:120],
                    title=(evidence.title or "Untitled evidence")[:500],
                    url=_safe_url(evidence.url) or "",
                    content=bounded_content,
                    collected_at=evidence.collected_at,
                    confidence=_bounded_confidence(evidence.confidence) or 0.0,
                    provenance=provenance,
                )
                evidence_by_id[safe_evidence.evidence_id] = safe_evidence
                cursor.execute(
                    """INSERT INTO vc_evidence
                         (id, organization_id, evaluation_id, source_category, source_name,
                          source_url, excerpt, observed_at, provenance, confidence, provider_payload)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s::timestamptz, %s, %s, '{}'::jsonb)""",
                    (
                        safe_evidence.evidence_id, lease.organization_id, evaluation_id,
                        safe_evidence.source, safe_evidence.title, safe_evidence.url or None,
                        safe_evidence.content, safe_evidence.collected_at, provenance,
                        safe_evidence.confidence,
                    ),
                )

            result_json = _json_record(record)
            result_json["source_evidence"] = [item.to_dict() for item in evidence_by_id.values()]
            claim_plans = []
            serialized_claims = result_json.get("trust_claims", [])
            for index, claim in enumerate(record.trust_claims):
                plan = _claim_plan(claim, evidence_by_id)
                claim_plans.append(plan)
                if index >= len(serialized_claims):
                    continue
                serialized = serialized_claims[index]
                status, _, valid_refs = plan
                if status in {"supported", "contradicted"}:
                    serialized["evidence_category"] = "known_verified"
                elif claim.evidence_category == "statistical_association" and valid_refs:
                    serialized["evidence_category"] = "statistical_association"
                else:
                    serialized["evidence_category"] = "unverifiable"
                # Model-generated URL fields are not authoritative. The claim
                # points only to persisted, exact evidence references.
                serialized["source"] = None
                serialized["evidence_references"] = [
                    {"evidence_id": evidence_id, "supporting_excerpt": excerpt}
                    for evidence_id, excerpt, _ in valid_refs
                ]
                serialized["source_page_number"] = claim.source_page_number
                serialized["source_artifact_id"] = (
                    record.raw_inputs.get("artifact_id") if claim.source_page_number else None
                )

            for index, claim in enumerate(record.trust_claims):
                claim_id = str(uuid.uuid4())
                status, source_kind, valid_refs = claim_plans[index]
                cursor.execute(
                    """INSERT INTO vc_claims
                         (id, organization_id, evaluation_id, claim_text, source_kind,
                          status, confidence, source_artifact_id, source_page_number)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        claim_id, lease.organization_id, evaluation_id,
                        (claim.claim_text or "")[:3000], source_kind, status,
                        _bounded_confidence(claim.confidence),
                        record.raw_inputs.get("artifact_id") if claim.source_page_number else None,
                        claim.source_page_number,
                    ),
                )
                for evidence_id, excerpt, _ in valid_refs:
                    cursor.execute(
                        """INSERT INTO vc_claim_evidence
                             (organization_id, claim_id, evidence_id, supporting_excerpt)
                           VALUES (%s, %s, %s, %s)""",
                        (lease.organization_id, claim_id, evidence_id, excerpt[:4000]),
                    )

            if usage is not None:
                cursor.execute(
                    """SELECT vc_settle_evaluation_usage(
                         %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        lease.organization_id, lease.job_id, lease.attempt_count,
                        lease.worker_id, lease.fencing_token,
                        usage.settlement_usd, usage.actual_cost_estimate_usd,
                        usage.uncertain_outcome or bool(usage.unmetered_calls),
                        usage.prompt_tokens, usage.completion_tokens,
                        usage.provider_calls, usage.search_queries,
                    ),
                )

            persisted_result = {
                **result_json,
                "run_metadata": {
                    "model_version": MODEL,
                    "prompt_version": PROMPT_VERSION,
                    "score_formula_version": SCORING_FORMULA_VERSION,
                    "deck_fingerprint": deck_fingerprint(record),
                    "wall_clock_seconds": record.timing.elapsed_seconds,
                    "summed_stage_seconds": record.timing.stage_duration_total_seconds,
                },
                "usage": usage.to_dict() if usage is not None else None,
            }
            evaluation_state = "awaiting_review" if job_status == "awaiting_review" else job_status
            cursor.execute(
                """UPDATE vc_evaluations
                   SET status = %s, result_json = %s::jsonb,
                       model_version = %s, prompt_version = %s,
                       score_formula_version = %s,
                       completed_at = CASE WHEN %s IN ('succeeded', 'partial', 'failed') THEN now() ELSE NULL END
                   WHERE organization_id = %s AND id = %s""",
                (
                    evaluation_state, json.dumps(persisted_result),
                    MODEL, PROMPT_VERSION,
                    SCORING_FORMULA_VERSION, evaluation_state,
                    lease.organization_id, evaluation_id,
                ),
            )
            cursor.execute(
                """INSERT INTO vc_job_stages
                     (id, organization_id, job_id, stage_key, status, checkpoint, completed_at)
                   VALUES (%s, %s, %s, 'persist_result', 'succeeded', %s::jsonb, now())
                   ON CONFLICT (job_id, stage_key) DO UPDATE SET
                     status = 'succeeded', checkpoint = EXCLUDED.checkpoint,
                     completed_at = now(), failure_code = NULL""",
                (
                    str(uuid.uuid4()), lease.organization_id, lease.job_id,
                    json.dumps({"evaluation_id": evaluation_id}),
                ),
            )
            cursor.execute(
                """UPDATE vc_jobs SET status = %s, failure_code = %s, failure_detail = %s,
                          completed_at = CASE WHEN %s IN ('succeeded', 'partial', 'failed') THEN now() ELSE NULL END,
                          lease_owner = NULL, lease_expires_at = NULL, heartbeat_at = now()
                   WHERE organization_id = %s AND id = %s""",
                (
                    job_status, failure_code, failure_detail, job_status,
                    lease.organization_id, lease.job_id,
                ),
            )
            cursor.execute(
                """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                   VALUES (%s, %s, %s, %s::jsonb)""",
                (
                    lease.organization_id, lease.job_id, job_status,
                    json.dumps({"failure_code": failure_code, "evaluation_id": evaluation_id}),
                ),
            )
