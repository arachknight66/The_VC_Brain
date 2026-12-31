"""/api/v1 Enterprise SSO configuration and human-reviewed deck metric extraction."""
from __future__ import annotations

import json
import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request

from api.database import DatabaseUnavailable
from api.deps import _identity, _require_admin, _require_writer, tenant_connection
from api.notifications import NotificationConfigurationError, _fernet
from api.schemas.v1 import MetricSuggestionReview, SsoConfigUpdate

router = APIRouter()

_METRIC_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("ARR", "USD", re.compile(r"(?:ARR|annual recurring revenue)[^0-9$]{0,20}\$?\s*([0-9]+(?:\.[0-9]+)?)\s*([kKmMbB])?", re.IGNORECASE)),
    ("MRR", "USD", re.compile(r"(?:MRR|monthly recurring revenue)[^0-9$]{0,20}\$?\s*([0-9]+(?:\.[0-9]+)?)\s*([kKmMbB])?", re.IGNORECASE)),
    ("Customers", "count", re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:paying|enterprise|active)\s+customers", re.IGNORECASE)),
    ("Gross Margin", "%", re.compile(r"gross margin[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*%", re.IGNORECASE)),
]


def _scale_numeric(raw_num: str, suffix: str | None) -> Decimal:
    value = Decimal(raw_num)
    if not suffix:
        return value
    s = suffix.lower()
    if s == "k":
        return value * Decimal("1000")
    if s == "m":
        return value * Decimal("1000000")
    if s == "b":
        return value * Decimal("1000000000")
    return value


@router.get("/integrations/sso")
def get_sso_integration(request: Request) -> dict:
    """Read Enterprise OIDC/SAML SSO configuration metadata (admin-only, never returns secrets)."""
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT protocol, issuer_url, client_id, encrypted_secret IS NOT NULL,
                              email_domains, enabled, updated_at
                       FROM vc_organization_sso_configs
                       WHERE organization_id = %s LIMIT 1""",
                    (identity.organization_id,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not row:
        return {"configured": False, "enabled": False}
    return {
        "configured": True,
        "protocol": row[0],
        "issuer_url": row[1],
        "client_id": row[2],
        "has_secret": bool(row[3]),
        "email_domains": row[4] or [],
        "enabled": bool(row[5]),
        "updated_at": row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
    }


@router.put("/integrations/sso")
def upsert_sso_integration(payload: SsoConfigUpdate, request: Request) -> dict:
    """Save Enterprise OIDC/SAML SSO configuration with encrypted secret storage."""
    _require_admin(request)
    identity = _identity(request)
    encrypted_secret = None
    if payload.client_secret:
        try:
            encrypted_secret = _fernet().encrypt(payload.client_secret.encode("utf-8")).decode("ascii")
        except NotificationConfigurationError as exc:
            raise HTTPException(status_code=503, detail="Encryption key is not configured for SSO secrets") from exc

    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_organization_sso_configs (
                           organization_id, protocol, issuer_url, client_id,
                           encrypted_secret, email_domains, enabled, updated_by, updated_at
                       ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, now())
                       ON CONFLICT (organization_id) DO UPDATE SET
                           protocol = EXCLUDED.protocol,
                           issuer_url = EXCLUDED.issuer_url,
                           client_id = EXCLUDED.client_id,
                           encrypted_secret = COALESCE(EXCLUDED.encrypted_secret, vc_organization_sso_configs.encrypted_secret),
                           email_domains = EXCLUDED.email_domains,
                           enabled = EXCLUDED.enabled,
                           updated_by = EXCLUDED.updated_by,
                           updated_at = now()""",
                    (
                        identity.organization_id,
                        payload.protocol,
                        payload.issuer_url,
                        payload.client_id,
                        encrypted_secret,
                        json.dumps(payload.email_domains),
                        payload.enabled,
                        identity.user_id,
                    ),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated enterprise sso configuration', %s::jsonb)""",
                    (
                        uuid.uuid4().hex,
                        identity.organization_id,
                        identity.user_id,
                        json.dumps({"protocol": payload.protocol, "enabled": payload.enabled, "domains": payload.email_domains}),
                    ),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "configured": True,
        "protocol": payload.protocol,
        "issuer_url": payload.issuer_url,
        "client_id": payload.client_id,
        "email_domains": payload.email_domains,
        "enabled": payload.enabled,
    }


@router.delete("/integrations/sso", status_code=204)
def delete_sso_integration(request: Request) -> None:
    """Remove Enterprise SSO configuration for this organization."""
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM vc_organization_sso_configs WHERE organization_id = %s",
                    (identity.organization_id,),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'deleted enterprise sso configuration', '{}'::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/companies/{company_id}/metric-suggestions")
def list_metric_suggestions(company_id: str, request: Request) -> dict:
    """List pending and reviewed automated metric extraction suggestions for a company."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, evidence_id, metric_name, unit, extracted_value,
                              observed_period, supporting_excerpt, status, created_at
                       FROM vc_metric_extraction_suggestions
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY created_at DESC LIMIT 50""",
                    (identity.organization_id, company_id),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "company_id": company_id,
        "suggestions": [
            {
                "suggestion_id": r[0],
                "evidence_id": r[1],
                "metric_name": r[2],
                "unit": r[3],
                "extracted_value": float(r[4]),
                "observed_period": r[5],
                "supporting_excerpt": r[6],
                "status": r[7],
                "created_at": r[8].isoformat() if hasattr(r[8], "isoformat") else str(r[8]),
            }
            for r in rows
        ],
    }


@router.post("/companies/{company_id}/metric-suggestions", status_code=201)
def extract_metric_suggestions(company_id: str, request: Request) -> dict:
    """Scan persisted evidence excerpts for candidate financial/traction metrics awaiting human review."""
    _require_writer(request)
    identity = _identity(request)
    created: list[dict] = []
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
                    """SELECT evidence.id, evidence.excerpt
                       FROM vc_evidence AS evidence
                       JOIN vc_evaluations AS evaluation
                         ON evaluation.organization_id = evidence.organization_id
                        AND evaluation.id = evidence.evaluation_id
                       WHERE evidence.organization_id = %s AND evaluation.company_id = %s
                       ORDER BY evidence.observed_at DESC LIMIT 40""",
                    (identity.organization_id, company_id),
                )
                evidence_rows = cursor.fetchall()
                for evidence_id, excerpt in evidence_rows:
                    if not isinstance(excerpt, str) or not excerpt.strip():
                        continue
                    for metric_name, unit, pattern in _METRIC_PATTERNS:
                        match = pattern.search(excerpt)
                        if not match:
                            continue
                        raw_num = match.group(1)
                        suffix = match.group(2) if match.lastindex and match.lastindex >= 2 else None
                        value = _scale_numeric(raw_num, suffix)
                        suggestion_id = f"msug_{uuid.uuid4().hex[:16]}"
                        cursor.execute(
                            """INSERT INTO vc_metric_extraction_suggestions (
                                   id, organization_id, company_id, evidence_id, metric_name,
                                   unit, extracted_value, supporting_excerpt, status, created_by
                               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s)
                               RETURNING created_at""",
                            (
                                suggestion_id,
                                identity.organization_id,
                                company_id,
                                evidence_id,
                                metric_name,
                                unit,
                                str(value),
                                excerpt[:500],
                                identity.user_id,
                            ),
                        )
                        created_at = cursor.fetchone()[0]
                        created.append({
                            "suggestion_id": suggestion_id,
                            "evidence_id": evidence_id,
                            "metric_name": metric_name,
                            "unit": unit,
                            "extracted_value": float(value),
                            "supporting_excerpt": excerpt[:500],
                            "status": "pending",
                            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
                        })
                        if len(created) >= 15:
                            break
                    if len(created) >= 15:
                        break
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {"company_id": company_id, "created_count": len(created), "suggestions": created}


@router.post("/companies/{company_id}/metric-suggestions/{suggestion_id}/review")
def review_metric_suggestion(
    company_id: str,
    suggestion_id: str,
    payload: MetricSuggestionReview,
    request: Request,
) -> dict:
    """Human review gate for an extracted metric suggestion (accept or dismiss)."""
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_metric_extraction_suggestions
                       SET status = %s, reviewed_by = %s, reviewed_at = now()
                       WHERE organization_id = %s AND company_id = %s AND id = %s AND status = 'pending'
                       RETURNING metric_name, extracted_value, unit""",
                    (payload.decision, identity.user_id, identity.organization_id, company_id, suggestion_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail="Pending metric suggestion not found")
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'reviewed metric extraction suggestion', %s::jsonb)""",
                    (
                        uuid.uuid4().hex,
                        identity.organization_id,
                        identity.user_id,
                        json.dumps({"suggestion_id": suggestion_id, "decision": payload.decision, "metric_name": row[0]}),
                    ),
                )
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "suggestion_id": suggestion_id,
        "status": payload.decision,
        "metric_name": row[0],
        "extracted_value": float(row[1]),
        "unit": row[2],
    }
