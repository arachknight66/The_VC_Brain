"""Tenant-scoped, immutable partner memo revisions."""
from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from api.database import tenant_connection

router = APIRouter(prefix="/api/v1/evaluations", tags=["memo revisions"])


class MemoRevisionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    content: dict[str, StrictStr]

    @field_validator("content")
    @classmethod
    def require_bounded_markdown(cls, value: dict[str, str]) -> dict[str, str]:
        if set(value) != {"markdown"}:
            raise ValueError("Memo revision must contain one markdown field")
        markdown = value["markdown"].strip()
        if not markdown:
            raise ValueError("Memo revision cannot be blank")
        if len(markdown) > 30000:
            raise ValueError("Memo revision is limited to 30,000 characters")
        return {"markdown": markdown}


def _identity(request: Request) -> Any:
    identity = getattr(request.state, "identity", None)
    if identity is None:
        raise HTTPException(status_code=401, detail="Identity assertion required")
    return identity


def _require_writer(request: Request) -> None:
    if getattr(request.state, "role", "") not in {"admin", "member"}:
        raise HTTPException(status_code=403, detail="Viewer access is read-only")


@router.get("/{evaluation_id}/memo-revisions")
def list_memo_revisions(evaluation_id: str, request: Request) -> dict:
    identity = _identity(request)
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM vc_evaluations WHERE organization_id=%s AND id=%s",
                (identity.organization_id, evaluation_id),
            )
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Evaluation not found")
            cursor.execute(
                """SELECT revision.id, revision.version, revision.content,
                          revision.author_user_id, revision.created_at
                   FROM vc_memo_revisions AS revision
                   WHERE revision.organization_id=%s AND revision.evaluation_id=%s
                   ORDER BY revision.version DESC LIMIT 100""",
                (identity.organization_id, evaluation_id),
            )
            rows = cursor.fetchall()
    revisions = [
        {
            "revision_id": row[0],
            "version": row[1],
            "content": row[2],
            "author_id": row[3],
            "created_at": row[4].isoformat(),
        }
        for row in rows
    ]
    return {
        "evaluation_id": evaluation_id,
        "latest_version": revisions[0]["version"] if revisions else 0,
        "revisions": revisions,
    }


@router.post("/{evaluation_id}/memo-revisions", status_code=201)
def create_memo_revision(evaluation_id: str, payload: MemoRevisionWrite, request: Request) -> dict:
    identity = _identity(request)
    _require_writer(request)
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            # Lock the parent to serialize first-write and concurrent revision attempts.
            cursor.execute(
                "SELECT id FROM vc_evaluations WHERE organization_id=%s AND id=%s FOR UPDATE",
                (identity.organization_id, evaluation_id),
            )
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Evaluation not found")
            cursor.execute(
                """SELECT COALESCE(MAX(version), 0) FROM vc_memo_revisions
                   WHERE organization_id=%s AND evaluation_id=%s""",
                (identity.organization_id, evaluation_id),
            )
            current_version = cursor.fetchone()[0]
            if current_version != payload.expected_version:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "memo_revision_conflict",
                        "message": "A teammate saved a newer memo revision.",
                        "current_version": current_version,
                    },
                )
            revision_id = uuid.uuid4().hex
            next_version = current_version + 1
            cursor.execute(
                """INSERT INTO vc_memo_revisions
                   (id, organization_id, evaluation_id, version, content, author_user_id)
                   VALUES (%s,%s,%s,%s,%s::jsonb,%s) RETURNING created_at""",
                (
                    revision_id,
                    identity.organization_id,
                    evaluation_id,
                    next_version,
                    json.dumps(payload.content),
                    identity.user_id,
                ),
            )
            created_at = cursor.fetchone()[0]
            cursor.execute(
                """INSERT INTO vc_audit_events
                   (id, organization_id, actor_user_id, action, metadata)
                   VALUES (%s,%s,%s,'created memo revision',%s::jsonb)""",
                (
                    uuid.uuid4().hex,
                    identity.organization_id,
                    identity.user_id,
                    json.dumps(
                        {
                            "evaluation_id": evaluation_id,
                            "revision_id": revision_id,
                            "version": next_version,
                        }
                    ),
                ),
            )
    return {
        "revision_id": revision_id,
        "evaluation_id": evaluation_id,
        "version": next_version,
        "content": payload.content,
        "author_user_id": identity.user_id,
        "created_at": created_at.isoformat(),
    }
