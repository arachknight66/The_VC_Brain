"""Network-isolated PDF/OCR extraction service (Phase 6 Track B).

Deploy as a separate internal-only container with NO database URL, NO OpenAI key,
and NO Supabase credentials (see ``docker/pdf-parser.Dockerfile`` and
``render-production.yaml``). Authenticates internal callers via a shared
``VC_BRAIN_PDF_SERVICE_TOKEN`` header.
"""
from __future__ import annotations

import os
import secrets

from fastapi import FastAPI, File, Header, HTTPException, UploadFile

from api.artifacts import (
    MAX_ARTIFACT_BYTES,
    ArtifactExtractionBusy,
    ArtifactInputError,
    extract_uploaded_document,
)

pdf_app = FastAPI(title="VC Brain Isolated PDF/OCR Service", version="0.1.0")


def _verify_internal_token(supplied: str | None) -> None:
    expected = os.getenv("VC_BRAIN_PDF_SERVICE_TOKEN", "").strip()
    if len(expected) < 24:
        raise HTTPException(status_code=503, detail="PDF parser service token is not configured")
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid PDF parser service token")


@pdf_app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "pdf-parser"}


@pdf_app.post("/extract")
async def extract_document(
    file: UploadFile = File(...),
    x_pdf_service_token: str | None = Header(default=None, alias="X-PDF-Service-Token"),
) -> dict:
    _verify_internal_token(x_pdf_service_token)
    raw = await file.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise HTTPException(status_code=413, detail="Pitch files must be 10 MB or smaller")
    try:
        extracted = extract_uploaded_document(file.filename or "deck.pdf", file.content_type, raw)
    except ArtifactExtractionBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ArtifactInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "filename": extracted.filename,
        "content_type": extracted.content_type,
        "byte_size": extracted.byte_size,
        "sha256": extracted.sha256,
        "text": extracted.deck_text,
        "pages": [
            {
                "page_number": page["page_number"],
                "text": page["text"],
                "extraction_method": page["extraction_method"],
            }
            for page in extracted.pages
        ],
    }
