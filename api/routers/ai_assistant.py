"""/api/v1 tenant-scoped Investor Chat and Natural-Language Discovery Search."""
from __future__ import annotations

import json
import re
import uuid

from fastapi import APIRouter, Header, HTTPException, Query, Request

from agents import investor_chat_agent, query_agent
from api.database import DatabaseUnavailable
from api.deps import _identity, _require_writer, tenant_connection
from api.interactive_budget import interactive_spend
from api.schemas.v1 import CompanyChatRequest

router = APIRouter()

MAX_CHAT_MESSAGES_PER_COMPANY = 100


@router.get("/companies/nl-search")
def natural_language_search_companies(
    request: Request,
    q: str = Query(..., min_length=1, max_length=400),
    limit: int = Query(25, ge=1, le=50),
    use_ai_filters: bool = Query(False),
    external_processing_acknowledged: bool = Query(False),
) -> dict:
    """Parse a compound natural-language query into tenant-scoped PostgreSQL filters."""
    identity = _identity(request)
    cleaned_query = q.strip()
    if not cleaned_query:
        raise HTTPException(status_code=422, detail="Search query must not be blank")
    if use_ai_filters and not external_processing_acknowledged:
        raise HTTPException(
            status_code=422,
            detail="Acknowledge external AI processing before enabling natural-language filter parsing",
        )

    with interactive_spend(identity.organization_id, identity.user_id) as usage:
        parsed_filters, parse_status = query_agent.parse_tenant_query(
            cleaned_query, use_ai_filters=use_ai_filters
        )
    if usage.budget_exhausted:
        parse_status = "budget_exhausted"

    clauses = ["organization_id = %s"]
    params: list[object] = [identity.organization_id]

    if parsed_filters.get("sector"):
        clauses.append("lower(COALESCE(sector, '')) LIKE %s")
        params.append(f"%{str(parsed_filters['sector']).lower()}%")
    if parsed_filters.get("stage"):
        clauses.append("lower(COALESCE(stage, '')) LIKE %s")
        params.append(f"%{str(parsed_filters['stage']).lower()}%")
    if parsed_filters.get("geography"):
        clauses.append("lower(COALESCE(geography, '')) LIKE %s")
        params.append(f"%{str(parsed_filters['geography']).lower()}%")
    if parsed_filters.get("pipeline_stage"):
        clauses.append("pipeline_stage = %s")
        params.append(parsed_filters["pipeline_stage"])

    keywords = parsed_filters.get("keywords") or []
    if keywords:
        kw_query = " ".join(str(k) for k in keywords)
        clauses.append(
            "(to_tsvector('simple', name || ' ' || COALESCE(sector, '') || ' ' || COALESCE(geography, '')) "
            "@@ plainto_tsquery('simple', %s) OR lower(name) LIKE %s)"
        )
        params.extend([kw_query, f"%{str(keywords[0]).lower()}%"])

    params.append(limit)
    sql = (
        "SELECT id, name, website_url, sector, stage, pipeline_stage, geography, updated_at "
        f"FROM vc_companies WHERE {' AND '.join(clauses)} "
        "ORDER BY updated_at DESC, id DESC LIMIT %s"
    )

    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "query": cleaned_query,
        "status": parse_status,
        "parsed_filters": parsed_filters,
        "results": [
            {
                "company_id": row[0],
                "name": row[1],
                "website_url": row[2],
                "sector": row[3],
                "stage": row[4],
                "pipeline_stage": row[5],
                "geography": row[6],
                "updated_at": row[7].isoformat() if hasattr(row[7], "isoformat") else str(row[7]),
            }
            for row in rows
        ],
    }


@router.get("/companies/{company_id}/chat")
def list_company_chat_messages(company_id: str, request: Request) -> dict:
    """List persisted, organization-shared Investor Chat messages for a company dossier."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s LIMIT 1",
                    (identity.organization_id, company_id),
                )
                if cursor.fetchone() is None:
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    """SELECT id, role, author_user_id, content, reasoning_steps,
                              cited_evidence_ids, provider_status, created_at
                       FROM vc_company_chat_messages
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY created_at ASC, id ASC
                       LIMIT %s""",
                    (identity.organization_id, company_id, MAX_CHAT_MESSAGES_PER_COMPANY),
                )
                rows = cursor.fetchall()
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "company_id": company_id,
        "messages": [
            {
                "message_id": row[0],
                "role": row[1],
                "author_user_id": row[2],
                "content": row[3],
                "reasoning_steps": row[4] or [],
                "cited_evidence_ids": row[5] or [],
                "provider_status": row[6],
                "created_at": row[7].isoformat() if hasattr(row[7], "isoformat") else str(row[7]),
            }
            for row in rows
        ],
        "max_messages": MAX_CHAT_MESSAGES_PER_COMPANY,
    }


@router.post("/companies/{company_id}/chat", status_code=201)
def post_company_chat_message(
    company_id: str,
    payload: CompanyChatRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    """Ask a grounded Investor Chat question over a company's persisted evidence ledger."""
    _require_writer(request)
    identity = _identity(request)
    if not payload.external_processing_acknowledged:
        raise HTTPException(
            status_code=422,
            detail="Acknowledge external AI processing before sending an Investor Chat question",
        )
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")

    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, name, sector, stage, pipeline_stage, geography
                       FROM vc_companies
                       WHERE organization_id = %s AND id = %s
                       LIMIT 1""",
                    (identity.organization_id, company_id),
                )
                company_row = cursor.fetchone()
                if company_row is None:
                    raise HTTPException(status_code=404, detail="Company not found")

                cursor.execute(
                    """SELECT id, role, author_user_id, content, reasoning_steps,
                              cited_evidence_ids, provider_status, created_at
                       FROM vc_company_chat_messages
                       WHERE organization_id = %s AND (
                           idempotency_key = %s OR id = (
                               SELECT question.id || '_reply' FROM vc_company_chat_messages AS question
                               WHERE question.organization_id = %s AND question.idempotency_key = %s
                           )
                       )
                       ORDER BY created_at ASC, id ASC""",
                    (identity.organization_id, idempotency_key, identity.organization_id, idempotency_key),
                )
                replayed = cursor.fetchall()
                if replayed:
                    return {
                        "company_id": company_id,
                        "replayed": True,
                        "messages": [
                            {
                                "message_id": r[0],
                                "role": r[1],
                                "author_user_id": r[2],
                                "content": r[3],
                                "reasoning_steps": r[4] or [],
                                "cited_evidence_ids": r[5] or [],
                                "provider_status": r[6],
                                "created_at": r[7].isoformat() if hasattr(r[7], "isoformat") else str(r[7]),
                            }
                            for r in replayed
                        ],
                    }

                cursor.execute(
                    """SELECT COUNT(*) FROM vc_company_chat_messages
                       WHERE organization_id = %s AND company_id = %s""",
                    (identity.organization_id, company_id),
                )
                existing_count = int(cursor.fetchone()[0])
                if existing_count >= MAX_CHAT_MESSAGES_PER_COMPANY:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This dossier has reached the {MAX_CHAT_MESSAGES_PER_COMPANY}-message chat retention limit.",
                    )

                cursor.execute(
                    """SELECT evidence.id, evidence.source_category, evidence.source_name, evidence.excerpt
                       FROM vc_evidence AS evidence
                       JOIN vc_evaluations AS evaluation
                         ON evaluation.organization_id = evidence.organization_id
                        AND evaluation.id = evidence.evaluation_id
                       WHERE evidence.organization_id = %s AND evaluation.company_id = %s
                       ORDER BY evidence.observed_at DESC
                       LIMIT 25""",
                    (identity.organization_id, company_id),
                )
                evidence_items = [
                    {
                        "evidence_id": r[0],
                        "source_category": r[1],
                        "source_name": r[2],
                        "excerpt": r[3],
                    }
                    for r in cursor.fetchall()
                ]

                cursor.execute(
                    """SELECT claim.claim_text, claim.status
                       FROM vc_claims AS claim
                       JOIN vc_evaluations AS evaluation
                         ON evaluation.organization_id = claim.organization_id
                        AND evaluation.id = claim.evaluation_id
                       WHERE claim.organization_id = %s AND evaluation.company_id = %s
                       ORDER BY claim.created_at DESC
                       LIMIT 25""",
                    (identity.organization_id, company_id),
                )
                claims = [{"claim_text": r[0], "status": r[1]} for r in cursor.fetchall()]

                cursor.execute(
                    """SELECT role, content
                       FROM vc_company_chat_messages
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY created_at DESC, id DESC
                       LIMIT 6""",
                    (identity.organization_id, company_id),
                )
                history = [{"role": r[0], "content": r[1]} for r in reversed(cursor.fetchall())]

        dossier_context = {
            "company": {
                "company_id": company_row[0],
                "name": company_row[1],
                "sector": company_row[2],
                "stage": company_row[3],
                "pipeline_stage": company_row[4],
                "geography": company_row[5],
            },
            "evidence": evidence_items,
            "claims": claims,
        }
        with interactive_spend(identity.organization_id, identity.user_id) as usage:
            reply = investor_chat_agent.answer_dossier_question(
                dossier_context, payload.question, history=history
            )
        if usage.budget_exhausted:
            reply = investor_chat_agent.budget_exhausted_reply()

        user_msg_id = f"chat_{uuid.uuid4().hex[:16]}"
        # Both rows share one transaction timestamp, so the id decides their order,
        # and a replayed request finds the reply through it.
        assistant_msg_id = f"{user_msg_id}_reply"
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_company_chat_messages (
                           id, organization_id, company_id, role, author_user_id,
                           content, reasoning_steps, cited_evidence_ids, provider_status, idempotency_key
                       ) VALUES (%s, %s, %s, 'user', %s, %s, '[]'::jsonb, '[]'::jsonb, 'available', %s)
                       RETURNING created_at""",
                    (user_msg_id, identity.organization_id, company_id, identity.user_id, payload.question, idempotency_key),
                )
                user_created = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO vc_company_chat_messages (
                           id, organization_id, company_id, role, author_user_id,
                           content, reasoning_steps, cited_evidence_ids, provider_status
                       ) VALUES (%s, %s, %s, 'assistant', NULL, %s, %s::jsonb, %s::jsonb, %s)
                       RETURNING created_at""",
                    (
                        assistant_msg_id,
                        identity.organization_id,
                        company_id,
                        reply["answer"],
                        json.dumps(reply["reasoning_steps"]),
                        json.dumps(reply["cited_evidence_ids"]),
                        reply["status"],
                    ),
                )
                assistant_created = cursor.fetchone()[0]
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "company_id": company_id,
        "replayed": False,
        "messages": [
            {
                "message_id": user_msg_id,
                "role": "user",
                "author_user_id": identity.user_id,
                "content": payload.question,
                "reasoning_steps": [],
                "cited_evidence_ids": [],
                "provider_status": "available",
                "created_at": user_created.isoformat() if hasattr(user_created, "isoformat") else str(user_created),
            },
            {
                "message_id": assistant_msg_id,
                "role": "assistant",
                "author_user_id": None,
                "content": reply["answer"],
                "reasoning_steps": reply["reasoning_steps"],
                "cited_evidence_ids": reply["cited_evidence_ids"],
                "provider_status": reply["status"],
                "created_at": assistant_created.isoformat() if hasattr(assistant_created, "isoformat") else str(assistant_created),
            },
        ],
    }
