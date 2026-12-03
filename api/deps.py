"""Shared dependencies, auth guards, and runtime facade helpers for /api/v1 routers."""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool as _real_run_in_threadpool

from api import semantic_search
from api.database import (
    DatabaseUnavailable,
    list_user_organizations as _real_list_user_organizations,
    tenant_connection as _real_tenant_connection,
)
from api.jobs import PostgresJobRepository
from api.operations import organization_operations_overview as _real_organization_operations_overview
from api.private_storage import SupabasePrivateStorage

jobs = PostgresJobRepository()


def _v1_override(name: str, default):
    import api.v1 as v1

    candidate = getattr(v1, name, default)
    return candidate


def _identity(request: Request):
    fn = _v1_override("_identity", _identity)
    if fn is not _identity:
        return fn(request)
    return request.state.identity


def _role(request: Request) -> str:
    fn = _v1_override("_role", _role)
    if fn is not _role:
        return fn(request)
    role = getattr(request.state, "role", None)
    return role if role is not None else _identity(request).role


def _require_writer(request: Request) -> None:
    fn = _v1_override("_require_writer", _require_writer)
    if fn is not _require_writer:
        fn(request)
        return
    if _role(request) not in {"admin", "member"}:
        raise HTTPException(status_code=403, detail="Read-only members cannot modify this workspace")


def _require_admin(request: Request) -> None:
    fn = _v1_override("_require_admin", _require_admin)
    if fn is not _require_admin:
        fn(request)
        return
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Organization admin permission is required")


def tenant_connection(*args, **kwargs):
    fn = _v1_override("tenant_connection", tenant_connection)
    if fn is not tenant_connection:
        return fn(*args, **kwargs)
    return _real_tenant_connection(*args, **kwargs)


def list_user_organizations(*args, **kwargs):
    fn = _v1_override("list_user_organizations", list_user_organizations)
    if fn is not list_user_organizations:
        return fn(*args, **kwargs)
    return _real_list_user_organizations(*args, **kwargs)


async def run_in_threadpool(*args, **kwargs):
    fn = _v1_override("run_in_threadpool", run_in_threadpool)
    if fn is not run_in_threadpool:
        return await fn(*args, **kwargs)
    return await _real_run_in_threadpool(*args, **kwargs)


def organization_operations_overview(*args, **kwargs):
    fn = _v1_override("organization_operations_overview", organization_operations_overview)
    if fn is not organization_operations_overview:
        return fn(*args, **kwargs)
    return _real_organization_operations_overview(*args, **kwargs)


def _validate_task_assignee(cursor, organization_id: str, assigned_to: str | None) -> None:
    if assigned_to is None:
        return
    cursor.execute(
        "SELECT 1 FROM vc_memberships WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL",
        (organization_id, assigned_to),
    )
    if not cursor.fetchone():
        raise HTTPException(status_code=422, detail="Task assignee must be an active member of this organization")

def _load_task(cursor, organization_id: str, task_id: str) -> dict:
    cursor.execute(
        """SELECT task.id, task.company_id, task.title, task.description, task.status,
                  CASE WHEN active_member.user_id IS NULL THEN NULL ELSE task.assigned_to END,
                  assignee.display_name, assignee.email, task.due_at, task.version,
                  task.created_by, task.updated_by, task.created_at, task.updated_at, task.completed_at
           FROM vc_company_tasks AS task
           LEFT JOIN vc_memberships AS active_member
             ON active_member.organization_id = task.organization_id
            AND active_member.user_id = task.assigned_to AND active_member.revoked_at IS NULL
           LEFT JOIN vc_users AS assignee ON assignee.id = active_member.user_id
           WHERE task.organization_id = %s AND task.id = %s""",
        (organization_id, task_id),
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return {
        "task_id": row[0], "company_id": row[1], "title": row[2], "description": row[3],
        "status": row[4], "assigned_to": row[5], "assignee_name": row[6],
        "assignee_email": row[7], "due_at": row[8], "version": row[9],
        "created_by": row[10], "updated_by": row[11], "created_at": row[12],
        "updated_at": row[13], "completed_at": row[14],
    }

def _lock_organization(cursor, organization_id: str) -> None:
    cursor.execute("SELECT id FROM vc_organizations WHERE id = %s FOR UPDATE", (organization_id,))
    if cursor.fetchone() is None:
        raise HTTPException(status_code=404, detail="Organization not found")

def _prevent_last_admin_loss(cursor, organization_id: str, current_role: str, next_role: str | None) -> None:
    if current_role != "admin" or next_role == "admin":
        return
    cursor.execute(
        """SELECT count(*) FROM vc_memberships
           WHERE organization_id = %s AND role = 'admin' AND revoked_at IS NULL""",
        (organization_id,),
    )
    if cursor.fetchone()[0] <= 1:
        raise HTTPException(status_code=409, detail="Promote another active member to admin before removing or demoting the last administrator")

def _decode_cursor(cursor: str | None) -> tuple[datetime | None, str | None]:
    if not cursor:
        return None, None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
        stamp, company_id = data["updated_at"], data["id"]
        if not isinstance(stamp, str) or not isinstance(company_id, str):
            raise ValueError
        parsed_time = datetime.fromisoformat(stamp)
        if parsed_time.tzinfo is None:
            raise ValueError
        return parsed_time, company_id
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid search cursor") from exc

def _excerpt_contains_numeric_value(value: Decimal, excerpt: str) -> bool:
    for token in re.findall(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w.])", excerpt):
        try:
            if Decimal(token.replace(",", "")) == value:
                return True
        except Exception:
            continue
    return False
