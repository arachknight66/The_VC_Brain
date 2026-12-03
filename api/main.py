"""FastAPI app entrypoint (build.md Section 6)."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.artifacts import MAX_ARTIFACT_BYTES
from api.database import (
    DatabaseUnavailable,
    _connect,
    close_database_pool,
    current_membership,
)
from api.identity import IdentityAssertionError, verify_identity_assertion
from api.memo_revisions import router as memo_revisions_router
from api.routes import router
from api.v1 import router as v1_router

app = FastAPI(
    title="VC Brain API",
    description="Sources, screens, and produces evidence-backed investment memos for startup founders.",
    version="0.1.0",
    lifespan=None,  # assigned below after defining the optional worker lifecycle
)
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "VC_BRAIN_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_http_logger = logging.getLogger("vc_brain.http")


@app.middleware("http")
async def require_service_token(request: Request, call_next):
    """Keep legacy shared-workspace routes opt-in and behind a server-to-server token."""
    expected = os.getenv("VC_BRAIN_SERVICE_TOKEN", "").strip()
    legacy_api_route = request.url.path.startswith(("/founders", "/scanners", "/signals", "/dashboard"))
    if legacy_api_route and os.getenv("NODE_ENV", "").lower() == "production":
        return JSONResponse(
            status_code=410,
            content={"detail": "Legacy API routes are disabled in production; use the tenant-scoped versioned API"},
        )
    if legacy_api_route and os.getenv("VC_BRAIN_LEGACY_API_ENABLED", "false").strip().lower() != "true":
        return JSONResponse(status_code=410, content={"detail": "Legacy API routes are disabled"})
    if legacy_api_route and not expected:
        return JSONResponse(status_code=503, content={"detail": "Legacy API service authentication is not configured"})
    if legacy_api_route and not secrets.compare_digest(
        request.headers.get("x-vc-brain-service-token", ""), expected
    ):
        return JSONResponse(status_code=401, content={"detail": "Invalid service credentials"})
    return await call_next(request)


@app.middleware("http")
async def bound_artifact_request_size(request: Request, call_next):
    """Reject oversized or unbounded uploads before multipart parsing spools them."""
    if request.url.path == "/api/v1/intake/upload":
        raw_length = request.headers.get("content-length")
        if not raw_length or not raw_length.isdigit():
            return JSONResponse(status_code=411, content={"detail": "Content-Length is required for pitch uploads"})
        if int(raw_length) > MAX_ARTIFACT_BYTES + 256 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Pitch files must be 10 MB or smaller"})
    return await call_next(request)


@app.middleware("http")
async def require_identity_assertion(request: Request, call_next):
    """Authenticate versioned product APIs and recheck membership on each request."""
    if not request.url.path.startswith("/api/v1/"):
        return await call_next(request)

    secret = os.getenv("VC_BRAIN_INTERNAL_JWT_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        return JSONResponse(status_code=503, content={"detail": "Identity assertion verification is not configured"})
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return JSONResponse(status_code=401, content={"detail": "Identity assertion required"})
    try:
        identity = verify_identity_assertion(token, secret=secret)
    except IdentityAssertionError:
        return JSONResponse(status_code=401, content={"detail": "Invalid identity assertion"})

    invitation_acceptance = request.url.path == "/api/v1/invitations/accept"
    organization_context = request.url.path == "/api/v1/organizations"
    organization_lifecycle_access = request.url.path in {
        "/api/v1/organization", "/api/v1/organization/restore",
    }
    if not invitation_acceptance and not organization_context:
        try:
            if organization_lifecycle_access:
                active_role = await run_in_threadpool(current_membership, identity, allow_deletion_pending=True)
            else:
                active_role = await run_in_threadpool(current_membership, identity)
        except DatabaseUnavailable:
            return JSONResponse(status_code=503, content={"detail": "Membership service unavailable"})
        if active_role is None:
            return JSONResponse(status_code=403, content={"detail": "Organization membership is no longer active"})
        if active_role == "deletion_pending":
            return JSONResponse(
                status_code=423,
                content={"error": "organization_deletion_pending", "detail": "This organization is read-only while deletion is pending"},
            )
    else:
        active_role = identity.role
    request.state.identity = identity
    request.state.role = active_role
    return await call_next(request)


@app.middleware("http")
async def correlate_http_request(request: Request, call_next):
    """Attach a safe correlation ID and emit body-free structured request logs."""
    supplied_id = request.headers.get("x-request-id", "")
    request_id = supplied_id if _REQUEST_ID_PATTERN.fullmatch(supplied_id) else str(uuid.uuid4())
    request.state.request_id = request_id
    started_at = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        _http_logger.error(json.dumps({
            "event": "http_request_failed",
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            "error_type": type(exc).__name__,
        }, sort_keys=True))
        raise
    response.headers["X-Request-ID"] = request_id
    _http_logger.info(json.dumps({
        "event": "http_request_completed",
        "request_id": request_id,
        "method": request.method,
        "path": request.url.path,
        "status_code": response.status_code,
        "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
    }, sort_keys=True))
    return response


app.include_router(router)
app.include_router(v1_router)
app.include_router(memo_revisions_router)

_inline_worker = None
_inline_worker_thread: threading.Thread | None = None


def start_bounded_worker() -> None:
    """Optionally run one serial consumer beside FastAPI on the free service."""
    global _inline_worker, _inline_worker_thread
    if os.getenv("VC_BRAIN_RUN_BOUNDED_WORKER", "false").strip().lower() != "true":
        return
    from api.worker import BoundedWorker, configured_organization_ids

    organization_ids = configured_organization_ids()
    if not organization_ids:
        logging.getLogger("vc_brain.worker").error(
            "Inline worker requested but VC_BRAIN_WORKER_ORGANIZATION_IDS is empty; worker remains off"
        )
        return
    _inline_worker = BoundedWorker(organization_ids=organization_ids)
    _inline_worker_thread = threading.Thread(
        target=_inline_worker.run_forever,
        name="vc-brain-bounded-worker",
        daemon=True,
    )
    _inline_worker_thread.start()


def stop_bounded_worker() -> None:
    if _inline_worker is not None:
        _inline_worker.stop()
    if _inline_worker_thread is not None:
        _inline_worker_thread.join(timeout=5)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_bounded_worker()
    try:
        yield
    finally:
        stop_bounded_worker()
        close_database_pool()


app.router.lifespan_context = lifespan


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def readiness():
    """Report whether PostgreSQL is reachable and the current product schema exists."""
    try:
        with _connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT to_regclass('public.vc_artifact_pages') IS NOT NULL "
                "AND to_regclass('public.vc_storage_reservations') IS NOT NULL"
            )
            schema_ready = bool(cursor.fetchone()[0])
    except Exception:  # noqa: BLE001
        return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "postgresql"})
    if not schema_ready:
        return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "product_schema"})
    return {"status": "ready", "dependency": "postgresql"}
