"""Isolated, bounded PDF text extraction subprocess; input path comes from API tempfile."""
from __future__ import annotations

import json
import resource
import shutil
import sys
from pathlib import Path


def _set_limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (24, 24))
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
    # A parser crash must not leave a core file containing uploaded document
    # contents or process memory in the temporary working directory.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))


def main() -> int:
    _set_limits()
    from pypdf import PdfReader

    try:
        reader = PdfReader(sys.argv[1], strict=False)
        if reader.is_encrypted:
            return _emit({"error": "encrypted", "pages": []})
        if len(reader.pages) > 50:
            return _emit({"error": "page_limit", "pages": []})
        pages = []
        total_chars = 0
        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if len(text.encode("utf-8")) > 20_000:
                return _emit({"error": "text_limit", "pages": []})
            total_chars += len(text.encode("utf-8"))
            if total_chars > 1_000_000:
                return _emit({"error": "text_limit", "pages": []})
            pages.append({
                "page_number": page_number,
                "text": text,
                "extraction_method": "selectable_text" if text else "image_unprocessed",
            })
        if any(not page["text"] for page in pages):
            ocr_error = _ocr_image_only_pages(Path(sys.argv[1]), pages)
            if ocr_error:
                return _emit({"error": ocr_error, "pages": []})
        if sum(len(page["text"].encode("utf-8")) for page in pages) > 1_000_000:
            return _emit({"error": "text_limit", "pages": []})
        return _emit({"pages": pages})
    except Exception:  # parser-specific exceptions vary across pypdf versions
        return _emit({"error": "invalid_pdf", "pages": []})


def _ocr_image_only_pages(pdf_path, pages: list[dict]) -> str | None:
    """OCR at most ten blank pages at bounded resolution and subprocess cost."""
    blank_indexes = [index for index, page in enumerate(pages) if not page["text"]]
    if not blank_indexes:
        return None
    if not shutil.which("tesseract"):
        for index in blank_indexes:
            pages[index]["extraction_method"] = "ocr_unavailable"
        return None
    try:
        import pypdfium2 as pdfium
        import pytesseract
    except ImportError:
        for index in blank_indexes:
            pages[index]["extraction_method"] = "ocr_unavailable"
        return None

    document = None
    try:
        document = pdfium.PdfDocument(str(pdf_path))
        for index in blank_indexes[:10]:
            bitmap = source_image = image = None
            try:
                page = document[index]
                width, height = page.get_size()
                longest_side = max(width, height)
                if longest_side <= 0:
                    pages[index]["extraction_method"] = "image_unreadable"
                    continue
                scale = min(1.5, 1600 / longest_side)
                bitmap = page.render(scale=scale, rotation=0)
                source_image = bitmap.to_pil()
                image = source_image.convert("L")
                text = pytesseract.image_to_string(
                    image, lang="eng", config="--psm 6", timeout=2.0,
                ).strip()
                # The stored page constraint is byte-oriented. Slice encoded
                # data and decode at a character boundary so multibyte OCR
                # output cannot exceed the limit or become invalid UTF-8.
                encoded = text.encode("utf-8")[:20_000]
                text = encoded.decode("utf-8", errors="ignore").rstrip()
                pages[index]["text"] = text
                pages[index]["extraction_method"] = "ocr" if text else "image_unreadable"
            except Exception:
                # A render/OCR failure is about this page, not the installed
                # runtime. Reserve ocr_unavailable for absent dependencies.
                pages[index]["extraction_method"] = "image_unreadable"
            finally:
                if image is not None:
                    try:
                        image.close()
                    except Exception:
                        pass
                if source_image is not None and source_image is not image:
                    try:
                        source_image.close()
                    except Exception:
                        pass
                if bitmap is not None:
                    try:
                        bitmap.close()
                    except Exception:
                        pass
    except Exception:
        # PDFium can fail to open a malformed document even when OCR binaries
        # are present. Preserve one status per original page and avoid claiming
        # that the deployment lacks OCR.
        for index in blank_indexes[:10]:
            if pages[index]["extraction_method"] == "image_unprocessed":
                pages[index]["extraction_method"] = "image_unreadable"
    finally:
        if document is not None:
            try:
                document.close()
            except Exception:
                pass
    for index in blank_indexes[10:]:
        pages[index]["extraction_method"] = "ocr_skipped_limit"
    return None


def _emit(payload: dict) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
