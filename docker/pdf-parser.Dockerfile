# Network-isolated PDF & OCR parser container (Phase 6 Track B).
# Runs with unprivileged UID 10002 and receives ZERO database, AI, or storage secrets.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --upgrade pip \
    && pip install --no-cache-dir \
        fastapi>=0.110 \
        uvicorn[standard]>=0.27 \
        python-multipart>=0.0.9 \
        pypdf>=4.0 \
        pypdfium2>=4.30 \
        Pillow>=10.0 \
        pytesseract>=0.3.13 \
    && useradd --system --uid 10002 --create-home pdfparser

COPY --chown=pdfparser:pdfparser api/__init__.py api/artifacts.py api/pdf_extract_worker.py api/pdf_service.py ./api/
USER 10002:10002

EXPOSE 8010
CMD ["sh", "-c", "exec python -m uvicorn api.pdf_service:pdf_app --host 0.0.0.0 --port \"${PORT:-8010}\""]
