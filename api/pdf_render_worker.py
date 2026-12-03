"""Render a small set of PDF pages in a resource-limited subprocess."""
from __future__ import annotations

import base64
import io
import json
import resource
import sys
from pathlib import Path


def _set_limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (24, 24))
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))


def main() -> int:
    _set_limits()
    import pypdfium2 as pdfium
    request = json.loads(sys.argv[2])
    numbers = request.get("pages")
    if (not isinstance(numbers, list) or not 1 <= len(numbers) <= 5
            or any(type(n) is not int or n < 1 for n in numbers)
            or len(set(numbers)) != len(numbers)):
        return _emit({"error": "invalid_pages"})
    document = None
    rendered = []
    try:
        document = pdfium.PdfDocument(str(Path(sys.argv[1])))
        if len(document) > 50 or any(n > len(document) for n in numbers):
            return _emit({"error": "invalid_pages"})
        for number in numbers:
            page = bitmap = source = image = None
            try:
                page = document[number - 1]
                width, height = page.get_size()
                if width <= 0 or height <= 0:
                    return _emit({"error": "unreadable_page"})
                bitmap = page.render(scale=min(1.8, 1600 / max(width, height)))
                source = bitmap.to_pil()
                image = source.convert("RGB")
                output = io.BytesIO()
                image.save(output, format="JPEG", quality=72, optimize=True)
                data = output.getvalue()
                if len(data) > 600_000:
                    return _emit({"error": "render_too_large"})
                rendered.append({"page_number": number, "jpeg_base64": base64.b64encode(data).decode("ascii")})
            finally:
                for resource_obj in (image, source, bitmap, page):
                    try:
                        if resource_obj is not None:
                            resource_obj.close()
                    except Exception:
                        pass
        return _emit({"pages": rendered})
    except Exception:
        return _emit({"error": "render_failed"})
    finally:
        if document is not None:
            try:
                document.close()
            except Exception:
                pass


def _emit(payload: dict) -> int:
    sys.stdout.write(json.dumps(payload, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
