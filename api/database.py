"""Small PostgreSQL access layer for tenant-scoped API services."""
from __future__ import annotations

import os
from contextlib import contextmanager
import threading
from typing import Iterator


class DatabaseUnavailable(RuntimeError):
    pass


_pool_lock = threading.Lock()
_connection_pool = None
_connection_pool_url = ""


def _connect():
    url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip() or os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseUnavailable("PostgreSQL is not configured")
    try:
        import psycopg
    except ImportError as exc:
        raise DatabaseUnavailable("Install psycopg[binary] to use PostgreSQL services") from exc
    try:
        return psycopg.connect(url, connect_timeout=5)
    except Exception as exc:  # noqa: BLE001
        raise DatabaseUnavailable("PostgreSQL is unavailable") from exc


def _get_pool():
    """Return a process-local bounded pool for tenant-scoped API work."""
    global _connection_pool, _connection_pool_url
    url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip() or os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseUnavailable("PostgreSQL is not configured")
    try:
        min_size = int(os.getenv("VC_BRAIN_DB_POOL_MIN_SIZE", "2"))
        max_size = int(os.getenv("VC_BRAIN_DB_POOL_MAX_SIZE", "20"))
    except ValueError as exc:
        raise DatabaseUnavailable("PostgreSQL pool size configuration must be integers") from exc
    if min_size < 1 or max_size < min_size or max_size > 100:
        raise DatabaseUnavailable("PostgreSQL pool sizes must satisfy 1 <= min <= max <= 100")
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise DatabaseUnavailable("Install psycopg[pool] to use PostgreSQL services") from exc

    with _pool_lock:
        if _connection_pool is not None and _connection_pool_url != url:
            _connection_pool.close()
            _connection_pool = None
        if _connection_pool is None:
            pool = ConnectionPool(
                conninfo=url,
                min_size=min_size,
                max_size=max_size,
                timeout=5,
                kwargs={"connect_timeout": 5},
                open=False,
            )
            try:
                pool.open(wait=True, timeout=5)
            except Exception as exc:  # noqa: BLE001
                pool.close()
                raise DatabaseUnavailable("PostgreSQL is unavailable") from exc
            _connection_pool = pool
            _connection_pool_url = url
    return _connection_pool


def close_database_pool() -> None:
    """Close pooled connections after the API has stopped its worker."""
    global _connection_pool, _connection_pool_url
    with _pool_lock:
        if _connection_pool is not None:
            _connection_pool.close()
            _connection_pool = None
            _connection_pool_url = ""


def _pool_connection_errors() -> tuple[type[BaseException], ...]:
    try:
        from psycopg import InterfaceError, OperationalError
        from psycopg_pool import PoolTimeout
    except ImportError:
        return ()
    return (PoolTimeout, OperationalError, InterfaceError)


@contextmanager
def tenant_connection(organization_id: str, user_id: str = "", *, snapshot: bool = False) -> Iterator[object]:
    """Open a tenant transaction, optionally as a repeatable-read read-only snapshot."""
    pool = _get_pool()
    try:
        with pool.connection() as connection:
            with connection.transaction():
                with connection.cursor() as cursor:
                    if snapshot:
                        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    cursor.execute(
                        "SELECT set_config('search_path', 'public, extensions, pg_temp', true), "
                        "set_config('app.organization_id', %s, true), "
                        "set_config('app.user_id', %s, true)",
                        (organization_id, user_id),
                    )
                yield connection
    except DatabaseUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, _pool_connection_errors()):
            raise DatabaseUnavailable("PostgreSQL is unavailable") from exc
        raise


def current_membership(identity, *, allow_deletion_pending: bool = False) -> str | None:
    """Return the active database role, if this user still belongs to the org."""
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT m.role, lower(u.email), organization.deleted_at
                FROM vc_memberships AS m
                JOIN vc_users AS u ON u.id = m.user_id
                JOIN vc_organizations AS organization ON organization.id = m.organization_id
                WHERE m.organization_id = %s AND m.user_id = %s
                  AND m.revoked_at IS NULL
                LIMIT 1
                """,
                (identity.organization_id, identity.user_id),
            )
            row = cursor.fetchone()
    # The web assertion proves identity and the requested organization. The
    # database is authoritative for the current role so role changes take
    # effect without requiring the browser session to be refreshed.
    if not row or row[1] != identity.email:
        return None
    if row[2] is not None and not allow_deletion_pending:
        return "deletion_pending"
    return row[0]


def list_user_organizations(identity) -> list[dict]:
    """Resolve the signed-in user's active organization memberships in PostgreSQL."""
    organizations: list[dict] = []
    with tenant_connection("organization-context", identity.user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT lower(email) FROM vc_users WHERE id=%s", (identity.user_id,))
            user = cursor.fetchone()
            if not user or user[0] != identity.email:
                return []
            cursor.execute(
                """SELECT organization_id, role FROM vc_memberships
                   WHERE user_id=%s AND revoked_at IS NULL ORDER BY organization_id""",
                (identity.user_id,),
            )
            memberships = cursor.fetchall()
            cursor.execute("UPDATE vc_users SET last_seen_at=now() WHERE id=%s", (identity.user_id,))
            for organization_id, role in memberships:
                cursor.execute("SELECT set_config('app.organization_id', %s, true)", (organization_id,))
                cursor.execute(
                    """SELECT id, name, deleted_at, purge_after, deletion_status
                       FROM vc_organizations WHERE id=%s LIMIT 1""",
                    (organization_id,),
                )
                row = cursor.fetchone()
                if row and role in {"admin", "member", "viewer"}:
                    organizations.append({
                        "id": row[0], "name": row[1], "deleted_at": row[2],
                        "purge_after": row[3], "deletion_status": row[4], "role": role,
                    })
    return organizations
