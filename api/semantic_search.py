"""Budgeted, opt-in pgvector search for tenant-owned summaries."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING
import json
import math
import os
import uuid
from urllib.request import Request, urlopen

from api.database import tenant_connection

DIMENSIONS = 1536
MODEL = "text-embedding-3-small"
MAX_INPUT_CHARACTERS = 4_000
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 20


def _price_per_million() -> Decimal | None:
    try:
        amount = Decimal(os.getenv("VC_BRAIN_OPENAI_EMBEDDING_USD_PER_1M", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def embeddings_enabled() -> bool:
    """Require explicit operator opt-in, credentials, and a unit price."""
    return (
        os.getenv("VC_BRAIN_ENABLE_SEMANTIC_SEARCH", "").strip().lower() == "true"
        and bool(os.getenv("OPENAI_API_KEY", "").strip())
        and _price_per_million() is not None
    )


def _reservation_amount(text: str) -> tuple[int, Decimal]:
    # Two tokens per character is intentionally conservative for bounded input.
    token_ceiling = max(1, len(text) * 2)
    price = _price_per_million()
    if price is None:
        raise ValueError("Embedding provider unit price is not configured")
    amount = Decimal(token_ceiling) * price / Decimal(1_000_000)
    # The reservation column stores nine decimal places. Round upward so a
    # small paid request can never round to zero or be reserved below estimate.
    amount = amount.quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)
    return token_ceiling, amount


def embed(
    text: str,
    *,
    organization_id: str,
    user_id: str,
    reservation_id: str | None = None,
) -> tuple[list[float] | None, str]:
    """Create one budget-reserved vector, returning an honest outcome status.

    Provider calls are never retried here. If the result or its usage receipt is
    uncertain, the reservation is settled at its full estimate so a retry must
    be an explicit new action with a new reservation ID.
    """
    if not embeddings_enabled():
        return None, "disabled"
    bounded_text = (text or "")[:MAX_INPUT_CHARACTERS]
    if not bounded_text.strip():
        return None, "disabled"

    _token_ceiling, estimate = _reservation_amount(bounded_text)
    reservation_id = reservation_id or str(uuid.uuid4())
    with tenant_connection(organization_id, user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT vc_reserve_semantic_embedding_usage(%s,%s,%s)",
                (organization_id, reservation_id, str(estimate)),
            )
            row = cursor.fetchone()
    if not row or not row[0]:
        return None, "budget_exhausted"

    body = json.dumps({
        "model": MODEL,
        "input": bounded_text,
        "dimensions": DIMENSIONS,
    }, separators=(",", ":")).encode("utf-8")
    request = Request(
        "https://api.openai.com/v1/embeddings",
        data=body,
        headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    vector = None
    status = "uncertain"
    actual_cost = estimate
    input_tokens = 0
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_RESPONSE_BYTES:
                raise ValueError("embedding response exceeds size limit")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("embedding response exceeds size limit")
        payload = json.loads(raw)
        data = payload.get("data") if isinstance(payload, dict) else None
        candidate = data[0].get("embedding") if isinstance(data, list) and data and isinstance(data[0], dict) else None
        usage = payload.get("usage") if isinstance(payload, dict) else None
        token_count = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        if not isinstance(token_count, int) or isinstance(token_count, bool) or token_count <= 0:
            raise ValueError("embedding provider omitted valid usage")
        input_tokens = token_count
        vector = _coerce_vector(candidate)
        if vector is None:
            status = "invalid_vector"
        else:
            price = _price_per_million()
            assert price is not None
            actual_cost = Decimal(input_tokens) * price / Decimal(1_000_000)
            actual_cost = actual_cost.quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)
            status = "available"
    except Exception:  # provider may have accepted the request before losing its reply
        vector = None
        status = "uncertain"
        actual_cost = estimate
        input_tokens = 0

    uncertain = status != "available"
    try:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT vc_settle_semantic_embedding_usage(%s,%s,%s,%s,%s)",
                    (organization_id, reservation_id, str(actual_cost), input_tokens, uncertain),
                )
                cursor.fetchone()
    except Exception:
        # The reservation remains outstanding in PostgreSQL and continues to
        # count against caps, even if settlement cannot be confirmed here.
        vector = None
        status = "uncertain"
    return vector, status


def index_summary(
    organization_id: str,
    user_id: str,
    *,
    entity_type: str,
    entity_id: str,
    company_id: str,
    summary: str,
    reservation_id: str | None = None,
) -> dict[str, str]:
    """Validate tenant source, then budget and persist its summary vector."""
    if entity_type not in {"company", "evaluation"} or not company_id or not entity_id:
        return {"status": "invalid_source"}
    bounded_summary = (summary or "")[:MAX_INPUT_CHARACTERS]
    if not bounded_summary.strip():
        return {"status": "invalid_source"}
    with tenant_connection(organization_id, user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM vc_companies WHERE organization_id=%s AND id=%s",
                (organization_id, company_id),
            )
            company = cursor.fetchone()
            if not company:
                return {"status": "invalid_source"}
            if entity_type == "company" and entity_id != company_id:
                return {"status": "invalid_source"}
            if entity_type == "evaluation":
                cursor.execute(
                    "SELECT id FROM vc_evaluations WHERE organization_id=%s AND company_id=%s AND id=%s",
                    (organization_id, company_id, entity_id),
                )
                if not cursor.fetchone():
                    return {"status": "invalid_source"}
            cursor.execute(
                """SELECT model, summary FROM vc_search_embeddings
                   WHERE organization_id=%s AND entity_type=%s AND entity_id=%s""",
                (organization_id, entity_type, entity_id),
            )
            existing = cursor.fetchone()
            if existing and existing[0] == MODEL and existing[1] == bounded_summary:
                return {"status": "already_indexed"}

    vector, embedding_status = embed(
        bounded_summary, organization_id=organization_id, user_id=user_id,
        reservation_id=reservation_id,
    )
    if vector is None:
        status = {
            "disabled": "disabled",
            "budget_exhausted": "budget_exhausted",
            "uncertain": "uncertain",
            "invalid_vector": "invalid_vector",
        }.get(embedding_status, "provider_unavailable")
        return {"status": status}

    try:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_search_embeddings
                       (organization_id,entity_type,entity_id,company_id,summary,embedding,model)
                       VALUES (%s,%s,%s,%s,%s,%s::vector,%s)
                       ON CONFLICT (organization_id,entity_type,entity_id) DO UPDATE SET
                         company_id=EXCLUDED.company_id, summary=EXCLUDED.summary,
                         embedding=EXCLUDED.embedding, model=EXCLUDED.model, updated_at=now()""",
                    (organization_id, entity_type, entity_id, company_id, bounded_summary, _vector_literal(vector), MODEL),
                )
    except Exception:
        # Provider usage has already been settled. Do not let a worker treat
        # this as an ordinary retryable failure and pay to repeat the call.
        return {"status": "indexed_persistence_failed"}
    return {"status": "indexed"}


def search(
    organization_id: str,
    user_id: str,
    query: str,
    *,
    limit: int = 20,
    use_embeddings: bool = False,
) -> dict:
    """Search private summaries, preferring vectors only on explicit request."""
    embedding_status = "disabled"
    if use_embeddings:
        if not embeddings_enabled():
            embedding_status = "disabled"
        else:
            with tenant_connection(organization_id, user_id) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT EXISTS(SELECT 1 FROM vc_search_embeddings WHERE organization_id=%s)",
                        (organization_id,),
                    )
                    indexed = cursor.fetchone()
            if not indexed or not indexed[0]:
                embedding_status = "no_indexed_rows"
            else:
                vector, embedding_status = embed(query, organization_id=organization_id, user_id=user_id)
                if vector is not None:
                    with tenant_connection(organization_id, user_id) as connection:
                        with connection.cursor() as cursor:
                            vector_text = _vector_literal(vector)
                            cursor.execute(
                                """SELECT e.entity_type,e.entity_id,e.company_id,c.name,e.summary,
                                          1-(e.embedding <=> %s::vector) AS score
                                   FROM vc_search_embeddings e JOIN vc_companies c
                                     ON c.organization_id=e.organization_id AND c.id=e.company_id
                                   WHERE e.organization_id=%s AND e.embedding IS NOT NULL
                                   ORDER BY e.embedding <=> %s::vector LIMIT %s""",
                                (vector_text, organization_id, vector_text, limit),
                            )
                            rows = cursor.fetchall()
                    if rows:
                        return {
                            "results": [_result(row) for row in rows],
                            "mode": "vector",
                            "embedding_status": embedding_status,
                        }
                    embedding_status = "no_indexed_rows"

    with tenant_connection(organization_id, user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """WITH docs AS (
                     SELECT 'company'::text AS entity_type,c.id AS entity_id,c.id AS company_id,c.name,
                            concat_ws(' ',c.name,c.sector,c.stage,c.geography,c.profile::text) AS summary,
                            to_tsvector('simple',concat_ws(' ',c.name,c.sector,c.stage,c.geography,c.profile::text)) AS document
                     FROM vc_companies c WHERE c.organization_id=%s
                     UNION ALL
                     SELECT 'evaluation',e.id,e.company_id,c.name,
                            e.result_json::text AS summary,
                            to_tsvector('simple',e.result_json::text) AS document
                     FROM vc_evaluations e JOIN vc_companies c ON c.organization_id=e.organization_id AND c.id=e.company_id
                     WHERE e.organization_id=%s AND e.status='succeeded' AND e.result_json IS NOT NULL
                   ) SELECT entity_type,entity_id,company_id,name,summary,ts_rank_cd(document,plainto_tsquery('simple',%s))
                     FROM docs WHERE document @@ plainto_tsquery('simple',%s)
                     ORDER BY 6 DESC,name LIMIT %s""",
                (organization_id, organization_id, query, query, limit),
            )
            results = [_result(row) for row in cursor.fetchall()]
    return {"results": results, "mode": "lexical", "embedding_status": embedding_status}


def _coerce_vector(value: object) -> list[float] | None:
    if not isinstance(value, list) or len(value) != DIMENSIONS:
        return None
    if any(isinstance(item, bool) or not isinstance(item, (float, int)) or not math.isfinite(item) for item in value):
        return None
    return [float(item) for item in value]


def _vector_literal(vector: list[float]) -> str:
    if len(vector) != DIMENSIONS or any(
        isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value)
        for value in vector
    ):
        raise ValueError("Invalid embedding vector")
    return "[" + ",".join(str(float(value)) for value in vector) + "]"


def _result(row) -> dict:
    return {"entity_type": row[0], "entity_id": row[1], "company_id": row[2],
            "company_name": row[3], "summary": row[4][:1200], "score": float(row[5] or 0)}
