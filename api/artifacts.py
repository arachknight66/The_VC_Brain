"""Bounded intake validation and page-level text extraction for pitch artifacts."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading

MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 50
MAX_EXTRACTED_TEXT_BYTES = 950_000
_TEXT_LIMIT_PER_PAGE = 20_000


class ArtifactExtractionBusy(RuntimeError):
    """The process reached its configured bound for concurrent PDF parsers."""


def _pdf_extraction_limit() -> int:
    try:
        configured = int(os.getenv("VC_BRAIN_MAX_CONCURRENT_PDF_EXTRACTIONS", "1"))
    except ValueError:
        configured = 1
    return max(1, min(configured, 8))


_pdf_extraction_slots = threading.BoundedSemaphore(_pdf_extraction_limit())


class ArtifactInputError(ValueError):
    pass


@dataclass(frozen=True)
class ExtractedDocument:
    filename: str
    content_type: str
    byte_size: int
    sha256: str
    pages: list[dict[str, int | str]]
    deck_text: str

    @property
    def page_count(self) -> int:
        return len(self.pages)


def extract_uploaded_document(filename: str, content_type: str, data: bytes) -> ExtractedDocument:
    """Validate an uploaded PDF/TXT/Markdown and extract bounded page text."""
    safe_name = Path(filename or "").name.strip()
    extension = Path(safe_name).suffix.lower()
    if extension not in {".pdf", ".txt", ".md", ".markdown"}:
        raise ArtifactInputError("Choose a supported PDF, TXT, or Markdown file")
    if not data:
        raise ArtifactInputError("The selected file is empty")
    if len(data) > MAX_ARTIFACT_BYTES:
        raise ArtifactInputError("Pitch files must be 10 MB or smaller")

    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ArtifactInputError("The file extension says PDF, but the content is not a valid PDF")
        pages = _extract_pdf_pages(data)
        canonical_type = "application/pdf"
    else:
        if b"\x00" in data:
            raise ArtifactInputError("Text uploads cannot contain binary data")
        try:
            text = data.decode("utf-8-sig").strip()
        except UnicodeDecodeError as exc:
            raise ArtifactInputError("Text uploads must use UTF-8 encoding") from exc
        if not text:
            raise ArtifactInputError("The selected file contains no readable text")
        if len(text.encode("utf-8")) > MAX_EXTRACTED_TEXT_BYTES:
            raise ArtifactInputError("Extracted text exceeds the 1 MB evaluation limit")
        pages = [{"page_number": 1, "text": text, "extraction_method": "selectable_text"}]
        canonical_type = "text/markdown" if extension in {".md", ".markdown"} else "text/plain"

    extracted_bytes = sum(len(str(page["text"]).encode("utf-8")) for page in pages)
    if extracted_bytes > MAX_EXTRACTED_TEXT_BYTES:
        raise ArtifactInputError("Extracted text exceeds the 1 MB evaluation limit")
    if not any(str(page["text"]).strip() for page in pages):
        if any(page.get("extraction_method") == "ocr_unavailable" for page in pages):
            raise ArtifactInputError(
                "This deck has no selectable text and OCR is unavailable in this deployment. Upload an accessible PDF or text export."
            )
        raise ArtifactInputError(
            "No readable text was found. OCR could not recover text from this image-only deck; upload an accessible PDF or text export."
        )
    deck_text = "\n\n".join(f"[Page {page['page_number']}]\n{page['text']}" for page in pages).strip()
    return ExtractedDocument(
        filename=safe_name,
        content_type=canonical_type,
        byte_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        pages=pages,
        deck_text=deck_text,
    )


def _extract_pdf_pages_remote(data: bytes, service_url: str, token: str) -> list[dict[str, int | str]]:
    import httpx

    base = service_url.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}"
    try:
        response = httpx.post(
            f"{base}/extract",
            headers={"X-PDF-Service-Token": token},
            files={"file": ("pitch.pdf", data, "application/pdf")},
            timeout=35.0,
        )
    except httpx.HTTPError as exc:
        raise ArtifactInputError("Isolated PDF parser service is temporarily unavailable.") from exc
    if response.status_code == 503:
        raise ArtifactExtractionBusy("PDF extraction is temporarily at capacity. Retry shortly.")
    if response.status_code == 413:
        raise ArtifactInputError("Pitch files must be 10 MB or smaller")
    if response.status_code != 200:
        detail = None
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = None
        raise ArtifactInputError(detail or "Could not read this PDF. Try exporting a fresh, unlocked copy.")
    payload = response.json()
    pages = payload.get("pages") if isinstance(payload, dict) else None
    if not isinstance(pages, list) or len(pages) > MAX_PDF_PAGES:
        raise ArtifactInputError("PDF extraction returned an invalid result")
    return pages


def _extract_pdf_pages(data: bytes) -> list[dict[str, int | str]]:
    remote_url = os.getenv("VC_BRAIN_PDF_SERVICE_URL", "").strip()
    remote_token = os.getenv("VC_BRAIN_PDF_SERVICE_TOKEN", "").strip()
    if remote_url and remote_token:
        return _extract_pdf_pages_remote(data, remote_url, remote_token)
    if not _pdf_extraction_slots.acquire(blocking=False):
        raise ArtifactExtractionBusy("PDF extraction is temporarily at capacity. Retry shortly.")
    try:
        return _extract_pdf_pages_with_slot(data)
    finally:
        _pdf_extraction_slots.release()


def _extract_pdf_pages_with_slot(data: bytes) -> list[dict[str, int | str]]:
    with tempfile.TemporaryDirectory(prefix="vcbrain-pdf-") as temp_dir:
        directory = Path(temp_dir)
        directory.chmod(0o700)
        pdf_path = directory / "pitch.pdf"
        pdf_path.write_bytes(data)
        pdf_path.chmod(0o600)
        command = [sys.executable, str(Path(__file__).with_name("pdf_extract_worker.py")), str(pdf_path)]
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                cwd=str(directory),
                start_new_session=True,
                # Treat uploaded documents as hostile input: the parser needs
                # locale and executable lookup only, never application secrets
                # or loader flags inherited from the API process.
                env={
                    "PATH": os.defpath,
                    "LANG": "C.UTF-8",
                    "LC_ALL": "C.UTF-8",
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
            stdout, _stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise ArtifactInputError("PDF extraction and OCR exceeded its 30 second processing limit") from exc
        except (json.JSONDecodeError, OSError, subprocess.SubprocessError) as exc:
            raise ArtifactInputError("Could not read this PDF. Try exporting a fresh, unlocked copy.") from exc
        if process.returncode != 0:
            raise ArtifactInputError("Could not read this PDF. Try exporting a fresh, unlocked copy.")
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise ArtifactInputError("Could not read this PDF. Try exporting a fresh, unlocked copy.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("pages"), list):
        raise ArtifactInputError("PDF extraction returned an invalid result")
    # Keep the API-side contract bounded too. The extractor is an isolated
    # subprocess, but its JSON is still untrusted input to the request process:
    # enforce the same page/text limits before returning it to callers.
    pages = payload["pages"]
    if len(pages) > MAX_PDF_PAGES:
        raise ArtifactInputError("Pitch PDFs are limited to 50 pages")
    extracted_bytes = 0
    for page_number, page in enumerate(pages, start=1):
        if not isinstance(page, dict) or page.get("page_number") != page_number:
            raise ArtifactInputError("PDF extraction returned an invalid result")
        text = page.get("text")
        if not isinstance(text, str):
            raise ArtifactInputError("PDF extraction returned an invalid result")
        page_bytes = len(text.encode("utf-8"))
        if page_bytes > _TEXT_LIMIT_PER_PAGE:
            raise ArtifactInputError("Extracted text exceeds the 1 MB evaluation limit")
        extracted_bytes += page_bytes
        if extracted_bytes > MAX_EXTRACTED_TEXT_BYTES:
            raise ArtifactInputError("Extracted text exceeds the 1 MB evaluation limit")
        if page.get("extraction_method") not in {
            "selectable_text", "image_unprocessed", "ocr", "ocr_unavailable",
            "image_unreadable", "ocr_skipped_limit",
        }:
            raise ArtifactInputError("PDF extraction returned an invalid result")
    if payload.get("error") == "page_limit":
        raise ArtifactInputError("Pitch PDFs are limited to 50 pages")
    if payload.get("error") == "encrypted":
        raise ArtifactInputError("This PDF is password protected. Upload an unlocked copy.")
    if payload.get("error") == "ocr_unavailable":
        raise ArtifactInputError("OCR is unavailable in this deployment. Upload an accessible PDF or text export.")
    if payload.get("error") == "ocr_failed":
        raise ArtifactInputError("OCR could not read one or more image-only pages. Upload an accessible PDF or text export.")
    if payload.get("error"):
        raise ArtifactInputError("Could not read this PDF. Try exporting a fresh, unlocked copy.")
    return pages


def render_pdf_pages_for_vision(data: bytes, page_numbers: list[int]) -> list[dict[str, int | str]]:
    """Render at most five selected pages without persisting image files."""
    if not data.startswith(b"%PDF-") or len(data) > MAX_ARTIFACT_BYTES:
        raise ArtifactInputError("The stored pitch deck is not a supported PDF")
    if not 1 <= len(page_numbers) <= 5 or any(type(n) is not int or n < 1 or n > MAX_PDF_PAGES for n in page_numbers):
        raise ArtifactInputError("Vision page selection is outside the supported bounds")
    with tempfile.TemporaryDirectory(prefix="vcbrain-pdf-vision-") as temp_dir:
        directory = Path(temp_dir)
        directory.chmod(0o700)
        pdf_path = directory / "pitch.pdf"
        pdf_path.write_bytes(data)
        pdf_path.chmod(0o600)
        command = [sys.executable, str(Path(__file__).with_name("pdf_render_worker.py")),
                   str(pdf_path), json.dumps({"pages": page_numbers}, separators=(",", ":"))]
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                cwd=str(directory), start_new_session=True,
                env={"PATH": os.defpath, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                     "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
            )
            stdout, _ = process.communicate(timeout=30)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise ArtifactInputError("Visual page rendering exceeded its 30 second limit") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise ArtifactInputError("Could not render selected deck pages") from exc
    if process.returncode != 0:
        raise ArtifactInputError("Could not render selected deck pages")
    try:
        payload = json.loads(stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ArtifactInputError("Page rendering returned an invalid result") from exc
    pages = payload.get("pages") if isinstance(payload, dict) else None
    if not isinstance(pages, list) or [p.get("page_number") for p in pages if isinstance(p, dict)] != page_numbers:
        raise ArtifactInputError("Page rendering returned an invalid result")
    for page in pages:
        try:
            image = base64.b64decode(page["jpeg_base64"], validate=True)
        except (KeyError, ValueError, TypeError) as exc:
            raise ArtifactInputError("Page rendering returned invalid image data") from exc
        if not image.startswith(b"\xff\xd8\xff") or len(image) > 600_000:
            raise ArtifactInputError("Rendered page exceeded the image processing limit")
    return pages
