from __future__ import annotations

import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import Response, UploadFile

from api.artifacts import ArtifactInputError, extract_uploaded_document
from api.private_storage import PrivateStorageError, SupabasePrivateStorage


def test_text_upload_is_utf8_checked_and_page_addressable():
    document = extract_uploaded_document("deck.md", "text/markdown", b"# Slide 1\nClimate platform")

    assert document.content_type == "text/markdown"
    assert document.page_count == 1
    assert document.pages[0] == {"page_number": 1, "text": "# Slide 1\nClimate platform", "extraction_method": "selectable_text"}
    assert "[Page 1]" in document.deck_text


def test_text_upload_rejects_misleading_extension_and_invalid_utf8():
    with pytest.raises(ArtifactInputError, match="supported PDF, TXT, or Markdown"):
        extract_uploaded_document("deck.exe", "application/pdf", b"plain text")
    with pytest.raises(ArtifactInputError, match="UTF-8"):
        extract_uploaded_document("deck.txt", "text/plain", b"\xff")


def test_upload_size_limit_is_checked_before_parsing():
    with pytest.raises(ArtifactInputError, match="10 MB"):
        extract_uploaded_document("deck.txt", "text/plain", b"x" * (10 * 1024 * 1024 + 1))
    with pytest.raises(ArtifactInputError, match="1 MB"):
        extract_uploaded_document("deck.txt", "text/plain", b"x" * (950_001))


def test_pdf_parser_subprocess_does_not_inherit_application_secrets(monkeypatch):
    import json
    import os
    from types import SimpleNamespace

    import api.artifacts as artifacts

    captured = {}

    def fake_process(*_args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            pid=321,
            returncode=0,
            communicate=lambda **_kwargs: (json.dumps({"pages": [
                {"page_number": 1, "text": "page text", "extraction_method": "selectable_text"},
            ]}), None),
        )

    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", "must-not-reach-parser")
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("LD_PRELOAD", "/tmp/attacker.so")
    monkeypatch.setattr(artifacts.subprocess, "Popen", fake_process)

    pages = artifacts._extract_pdf_pages_with_slot(b"%PDF-test")

    assert pages[0]["text"] == "page text"
    assert "VC_BRAIN_INTERNAL_JWT_SECRET" not in captured["env"]
    assert "DATABASE_URL" not in captured["env"]
    assert "LD_PRELOAD" not in captured["env"]
    assert captured["env"]["PATH"] == os.defpath
    assert captured["env"]["LC_ALL"] == "C.UTF-8"
    assert captured["start_new_session"] is True
    assert captured["cwd"].startswith("/tmp/vcbrain-pdf-")


def test_pdf_timeout_kills_the_parser_process_group(monkeypatch):
    import subprocess

    import api.artifacts as artifacts

    killed = []

    class TimedOutProcess:
        pid = 456
        returncode = -9

        def __init__(self):
            self.calls = 0

        def communicate(self, *, timeout=None):
            self.calls += 1
            if self.calls == 1:
                assert timeout == 30
                raise subprocess.TimeoutExpired("pdf parser", timeout)
            return ("", None)

    process = TimedOutProcess()
    monkeypatch.setattr(artifacts.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(artifacts.os, "killpg", lambda pid, sig: killed.append((pid, sig)))

    with pytest.raises(ArtifactInputError, match="30 second processing limit"):
        artifacts._extract_pdf_pages_with_slot(b"%PDF-test")

    assert killed == [(456, artifacts.signal.SIGKILL)]
    assert process.calls == 2


def test_pdf_worker_sets_a_process_count_limit(monkeypatch):
    import resource

    import api.pdf_extract_worker as worker

    limits = {}
    monkeypatch.setattr(resource, "setrlimit", lambda key, value: limits.__setitem__(key, value))
    worker._set_limits()

    assert resource.RLIMIT_NPROC in limits
    assert limits[resource.RLIMIT_NPROC] == (32, 32)
    assert limits[resource.RLIMIT_CORE] == (0, 0)


def test_pdf_upload_rejects_invalid_or_oversized_page_count():
    with pytest.raises(ArtifactInputError, match="Could not read this PDF"):
        extract_uploaded_document("deck.pdf", "application/pdf", b"%PDF-not-a-real-file")


@pytest.mark.parametrize(
    ("pages", "message"),
    [
        ([{"page_number": number, "text": "", "extraction_method": "image_unprocessed"}
         for number in range(1, 52)], "limited to 50 pages"),
        ([{"page_number": 1, "text": "x" * 20_001, "extraction_method": "selectable_text"}],
         "Extracted text exceeds"),
    ],
)
def test_pdf_parent_rejects_extractor_results_outside_resource_bounds(monkeypatch, pages, message):
    import json
    from types import SimpleNamespace

    import api.artifacts as artifacts

    payload = json.dumps({"pages": pages})
    monkeypatch.setattr(
        artifacts.subprocess, "Popen",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, communicate=lambda **_kwargs: (payload, None),
        ),
    )

    with pytest.raises(ArtifactInputError, match=message):
        artifacts._extract_pdf_pages_with_slot(b"%PDF-test")


def test_image_only_pdf_reports_ocr_recovery_path():
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=612, height=792)
    stream = BytesIO()
    writer.write(stream)

    with pytest.raises(ArtifactInputError, match="OCR|No readable text"):
        extract_uploaded_document("image-only.pdf", "application/pdf", stream.getvalue())


def test_pdf_page_limit_is_enforced_inside_extractor():
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    for _ in range(51):
        writer.add_blank_page(width=612, height=792)
    stream = BytesIO()
    writer.write(stream)

    with pytest.raises(ArtifactInputError, match="limited to 50 pages"):
        extract_uploaded_document("large.pdf", "application/pdf", stream.getvalue())


def test_pdf_text_is_retained_with_original_page_number():
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    stream = BytesIO()
    writer = reportlab.Canvas(stream)
    writer.drawString(72, 720, "Grounded deck page one")
    writer.showPage()
    writer.save()

    document = extract_uploaded_document("deck.pdf", "application/pdf", stream.getvalue())

    assert document.page_count == 1
    assert document.pages == [{"page_number": 1, "text": "Grounded deck page one", "extraction_method": "selectable_text"}]
    assert "[Page 1]" in document.deck_text


def test_vision_page_renderer_returns_bounded_private_in_memory_images():
    import base64
    import importlib.util
    if importlib.util.find_spec("pypdfium2") is None:
        pytest.skip("pypdfium2 is not installed")
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    stream = BytesIO()
    writer = reportlab.Canvas(stream)
    writer.drawString(72, 720, "Visual page rendering smoke")
    writer.save()
    from api.artifacts import render_pdf_pages_for_vision

    pages = render_pdf_pages_for_vision(stream.getvalue(), [1])

    assert [page["page_number"] for page in pages] == [1]
    image = base64.b64decode(pages[0]["jpeg_base64"], validate=True)
    assert image.startswith(b"\xff\xd8\xff")
    assert len(image) <= 600_000


def test_vision_page_renderer_rejects_unbounded_selection():
    from api.artifacts import render_pdf_pages_for_vision

    with pytest.raises(ArtifactInputError, match="page selection"):
        render_pdf_pages_for_vision(b"%PDF-test", [1, 2, 3, 4, 5, 6])


def test_ocr_invalid_page_dimensions_emit_persistable_extraction_status(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    import api.pdf_extract_worker as worker

    class _Page:
        def get_size(self):
            return (0, 0)

    class _Document:
        def __init__(self, _path):
            pass

        def __getitem__(self, _index):
            return _Page()

        def close(self):
            pass

    pdfium = ModuleType("pypdfium2")
    pdfium.PdfDocument = _Document
    tesseract = ModuleType("pytesseract")
    monkeypatch.setitem(sys.modules, "pypdfium2", pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", tesseract)
    monkeypatch.setattr(worker.shutil, "which", lambda _name: "/usr/bin/tesseract")

    page_rows = [{"page_number": 1, "text": "", "extraction_method": "image_unprocessed"}]
    assert worker._ocr_image_only_pages(tmp_path / "deck.pdf", page_rows) is None
    assert page_rows[0]["extraction_method"] == "image_unreadable"


def test_ocr_render_failure_closes_resources_and_keeps_page_unreadable(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    import api.pdf_extract_worker as worker

    closed = []

    class _Image:
        def convert(self, _mode):
            return self

        def close(self):
            closed.append("image")

    class _Bitmap:
        def to_pil(self):
            return _Image()

        def close(self):
            closed.append("bitmap")

    class _Page:
        def get_size(self):
            return (612, 792)

        def render(self, **_kwargs):
            return _Bitmap()

    class _Document:
        def __init__(self, _path):
            pass

        def __getitem__(self, _index):
            return _Page()

        def close(self):
            closed.append("document")

    pdfium = ModuleType("pypdfium2")
    pdfium.PdfDocument = _Document
    tesseract = ModuleType("pytesseract")
    tesseract.image_to_string = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("timeout"))
    monkeypatch.setitem(sys.modules, "pypdfium2", pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", tesseract)
    monkeypatch.setattr(worker.shutil, "which", lambda _name: "/usr/bin/tesseract")

    page_rows = [{"page_number": 7, "text": "", "extraction_method": "image_unprocessed"}]
    assert worker._ocr_image_only_pages(tmp_path / "deck.pdf", page_rows) is None
    assert page_rows == [{"page_number": 7, "text": "", "extraction_method": "image_unreadable"}]
    assert closed == ["image", "bitmap", "document"]


def test_ocr_pdfium_open_failure_is_not_misreported_as_missing_runtime(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    import api.pdf_extract_worker as worker

    pdfium = ModuleType("pypdfium2")
    pdfium.PdfDocument = lambda _path: (_ for _ in ()).throw(ValueError("bad PDF"))
    tesseract = ModuleType("pytesseract")
    monkeypatch.setitem(sys.modules, "pypdfium2", pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", tesseract)
    monkeypatch.setattr(worker.shutil, "which", lambda _name: "/usr/bin/tesseract")

    page_rows = [
        {"page_number": 2, "text": "", "extraction_method": "image_unprocessed"},
        {"page_number": 5, "text": "", "extraction_method": "image_unprocessed"},
    ]
    assert worker._ocr_image_only_pages(tmp_path / "deck.pdf", page_rows) is None
    assert [page["page_number"] for page in page_rows] == [2, 5]
    assert [page["extraction_method"] for page in page_rows] == ["image_unreadable", "image_unreadable"]


def test_ocr_output_limit_is_measured_in_utf8_bytes(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    import api.pdf_extract_worker as worker

    class _Page:
        def get_size(self):
            return (612, 792)

        def render(self, **_kwargs):
            return SimpleNamespace(to_pil=lambda: SimpleNamespace(convert=lambda _mode: SimpleNamespace(close=lambda: None)), close=lambda: None)

    class _Document:
        def __init__(self, _path):
            pass

        def __getitem__(self, _index):
            return _Page()

        def close(self):
            pass

    pdfium = ModuleType("pypdfium2")
    pdfium.PdfDocument = _Document
    tesseract = ModuleType("pytesseract")
    tesseract.image_to_string = lambda *_args, **_kwargs: "é" * 20_000
    monkeypatch.setitem(sys.modules, "pypdfium2", pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", tesseract)
    monkeypatch.setattr(worker.shutil, "which", lambda _name: "/usr/bin/tesseract")

    page_rows = [{"page_number": 1, "text": "", "extraction_method": "image_unprocessed"}]
    assert worker._ocr_image_only_pages(tmp_path / "deck.pdf", page_rows) is None
    assert page_rows[0]["extraction_method"] == "ocr"
    assert len(page_rows[0]["text"].encode("utf-8")) <= 20_000


def test_ocr_page_limit_preserves_original_page_numbers(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    import api.pdf_extract_worker as worker

    class _Page:
        def get_size(self):
            return (0, 0)

    class _Document:
        def __init__(self, _path):
            pass

        def __getitem__(self, _index):
            return _Page()

        def close(self):
            pass

    pdfium = ModuleType("pypdfium2")
    pdfium.PdfDocument = _Document
    tesseract = ModuleType("pytesseract")
    monkeypatch.setitem(sys.modules, "pypdfium2", pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", tesseract)
    monkeypatch.setattr(worker.shutil, "which", lambda _name: "/usr/bin/tesseract")

    page_rows = [
        {"page_number": page_number, "text": "", "extraction_method": "image_unprocessed"}
        for page_number in range(4, 15)
    ]
    assert worker._ocr_image_only_pages(tmp_path / "deck.pdf", page_rows) is None
    assert [page["page_number"] for page in page_rows] == list(range(4, 15))
    assert [page["extraction_method"] for page in page_rows] == [
        *(["image_unreadable"] * 10), "ocr_skipped_limit",
    ]


class _Response:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = "storage error"
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP error")

    def json(self):
        return self._payload

    def iter_content(self, _chunk_size):
        yield b"stored bytes"


class _Session:
    def __init__(self, *, public: bool = False):
        self.public = public
        self.calls: list[tuple[str, str, dict]] = []

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return _Response(200, {"public": self.public})

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if "/sign/" in url:
            return _Response(200, {"signedURL": "/object/sign/private/path?token=short"})
        return _Response(200)

    def delete(self, url, **kwargs):
        self.calls.append(("DELETE", url, kwargs))
        return _Response(200)


def test_supabase_storage_refuses_public_bucket_and_uploads_with_server_credentials():
    public_session = _Session(public=True)
    public_store = SupabasePrivateStorage(
        "https://project.supabase.co", "server-key", "pitch-decks", session=public_session,
    )
    with pytest.raises(PrivateStorageError, match="must be private"):
        public_store.upload("org-a/eval-a/deck.pdf", b"%PDF-", "application/pdf")

    private_session = _Session()
    private_store = SupabasePrivateStorage(
        "https://project.supabase.co", "server-key", "pitch-decks", session=private_session,
    )
    private_store.upload("org-a/eval-a/deck.pdf", b"%PDF-", "application/pdf")
    signed = private_store.create_download_url("org-a/eval-a/deck.pdf")
    upload_call = next(call for call in private_session.calls if call[0] == "POST" and "/object/" in call[1])
    assert upload_call[2]["headers"]["Authorization"] == "Bearer server-key"
    assert signed.startswith("https://project.supabase.co/storage/v1/object/sign/")
    assert signed.endswith("?token=short")
    with pytest.raises(PrivateStorageError, match="Invalid private object key"):
        private_store.create_download_url("org-a/../other/deck.pdf")


@pytest.mark.parametrize("url", [
    "http://localhost.attacker.example",
    "http://127.0.0.1.attacker.example",
    "http://localhost@attacker.example",
])
def test_supabase_storage_rejects_loopback_lookalike_hosts(url):
    with pytest.raises(PrivateStorageError, match="Storage URL"):
        SupabasePrivateStorage(url, "server-key", "private-decks", session=_Session())


@pytest.mark.parametrize("url", ["http://localhost:54321", "http://127.0.0.1:54321"])
def test_supabase_storage_allows_exact_loopback_for_local_development(url):
    storage = SupabasePrivateStorage(url, "server-key", "private-decks", session=_Session())

    assert storage.project_url == url


def test_supabase_storage_lists_nested_objects_and_rejects_unsafe_names():
    class ListingSession(_Session):
        def post(self, url, **kwargs):
            self.calls.append(("POST", url, kwargs))
            prefix = kwargs["json"]["prefix"]
            if prefix == "":
                return _Response(200, [
                    {"name": "tenant", "id": None, "metadata": None},
                    {"name": "root.txt", "id": "object-1", "metadata": {"size": 12}},
                ])
            if prefix == "tenant/":
                return _Response(200, [{"name": "deck.pdf", "id": "object-2", "metadata": {"size": 20}}])
            return _Response(200, [])

    session = ListingSession()
    storage = SupabasePrivateStorage("https://project.supabase.co", "server-key", "private-decks", session=session)
    objects = storage.list_objects()
    assert [item["object_key"] for item in objects] == ["root.txt", "tenant/deck.pdf"]
    assert len([call for call in session.calls if call[0] == "GET"]) == 1

    class UnsafeListingSession(ListingSession):
        def post(self, url, **kwargs):
            return _Response(200, [{"name": "..", "id": "bad", "metadata": {"size": 1}}])

    unsafe = SupabasePrivateStorage("https://project.supabase.co", "server-key", "private-decks", session=UnsafeListingSession())
    with pytest.raises(PrivateStorageError, match="unsafe object name"):
        unsafe.list_objects()


def test_supabase_storage_can_list_only_one_tenant_namespace():
    class TenantListingSession(_Session):
        def post(self, url, **kwargs):
            self.calls.append(("POST", url, kwargs))
            assert kwargs["json"]["prefix"] == "a1b2c3/"
            return _Response(200, [{"name": "deck.pdf", "id": "object-a", "metadata": {"size": 1}}])

    session = TenantListingSession()
    storage = SupabasePrivateStorage("https://project.supabase.co", "server-key", "private-decks", session=session)
    assert storage.list_objects(prefix="a1b2c3/")[0]["object_key"] == "a1b2c3/deck.pdf"
    with pytest.raises(PrivateStorageError, match="Invalid private object prefix"):
        storage.list_objects(prefix="../other/")


def test_versioned_upload_queues_private_artifact_and_page_text(monkeypatch):
    import api.v1 as versioned_api

    captured = {}

    class _Store:
        def upload(self, key, data, content_type):
            captured["upload"] = (key, data, content_type)

        def delete(self, key):
            captured["deleted"] = key

        def delete_if_exists(self, key):
            captured["deleted"] = key

    monkeypatch.setattr(versioned_api, "_require_writer", lambda _request: None)
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: SimpleNamespace(organization_id="org-a", user_id="user-a"))
    monkeypatch.setattr(versioned_api.SupabasePrivateStorage, "from_environment", lambda: _Store())
    monkeypatch.setattr(versioned_api.jobs, "assert_intake_capacity", lambda **_kwargs: None)
    monkeypatch.setattr(versioned_api.jobs, "reserve_artifact_storage", lambda **_kwargs: "reserved")
    monkeypatch.setattr(versioned_api.jobs, "set_artifact_storage_object_key", lambda **_kwargs: None)
    monkeypatch.setattr(versioned_api.jobs, "cancel_artifact_storage_reservation", lambda **_kwargs: None)
    def _create_evaluation(**kwargs):
        captured["request"] = kwargs["request"]
        return {"job_id": "job-a", "company_id": "company-a", "evaluation_id": "eval-a", "replayed": False}

    monkeypatch.setattr(versioned_api.jobs, "create_evaluation", _create_evaluation)

    request = SimpleNamespace(headers={"content-length": "512"})
    file = UploadFile(filename="deck.md", file=BytesIO(b"## Page 1\nPrivate evidence"))
    response = Response()
    result = asyncio.run(versioned_api.submit_artifact_intake(
        request, response, file,
        founder_name="Founder", company_name="Company", external_processing_acknowledged=True,
        sector=None, stage=None, geography=None, intent="new_company", company_id=None,
        confirmed_distinct_company=False, confirm_company_alias=False,
        idempotency_key="upload-request-1",
    ))

    assert result["job_id"] == "job-a"
    assert captured["upload"][2] == "text/markdown"
    assert captured["request"]["artifact"]["pages"] == [{"page_number": 1, "text": "## Page 1\nPrivate evidence", "extraction_method": "selectable_text"}]
    assert captured["request"]["deck_text"].startswith("[Page 1]")
    assert response.headers["Idempotency-Replayed"] == "false"


def test_stale_storage_reservation_reaper_deletes_unlinked_objects_before_releasing_quota(monkeypatch):
    from api.jobs import PostgresJobRepository

    class Cursor:
        def __init__(self):
            self.queries = []
            self.deleted_keys = []
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, params=()):
            self.queries.append((query, params))
        def fetchall(self):
            return [("abandoned-upload", "org-hash/decks/abandoned.pdf"), ("crashed-before-key", None)]

    cursor = Cursor()
    class Connection:
        def cursor(self): return cursor
    class Context:
        def __enter__(self): return Connection()
        def __exit__(self, *_args): return False
    class Storage:
        def delete_if_exists(self, key): cursor.deleted_keys.append(key)

    monkeypatch.setattr("api.jobs.tenant_connection", lambda *_args: Context())
    count = PostgresJobRepository().reconcile_stale_artifact_storage_reservations(
        organization_id="org-1", user_id="admin-1", storage=Storage(),
        older_than_seconds=86400, batch_size=10,
    )

    selection, params = cursor.queries[1]
    assert "r.artifact_id IS NULL" in selection
    assert "NOT EXISTS" in selection and "vc_jobs" in selection
    assert params == ("org-1", 86400, 10)
    assert count == 2
    assert cursor.deleted_keys == ["org-hash/decks/abandoned.pdf"]
    assert sum("SET status='cancelled'" in query for query, _ in cursor.queries) == 2


def test_storage_recovery_treats_missing_object_as_already_deleted():
    class MissingObjectSession(_Session):
        def delete(self, url, **kwargs):
            self.calls.append(("DELETE", url, kwargs))
            return _Response(404)

    storage = SupabasePrivateStorage(
        "https://project.supabase.co", "server-key", "private-decks", session=MissingObjectSession(),
    )
    storage.delete_if_exists("org/decks/missing.pdf")


def test_pdf_extraction_has_a_process_wide_concurrency_cap(monkeypatch):
    import json
    import subprocess
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import api.artifacts as artifacts

    gate = threading.BoundedSemaphore(2)
    monkeypatch.setattr(artifacts, "_pdf_extraction_slots", gate)
    started = threading.Event()
    release = threading.Event()
    counters_lock = threading.Lock()
    active = 0
    maximum_active = 0
    both_started = threading.Event()

    def blocking_worker(*_args, **_kwargs):
        nonlocal active, maximum_active
        with counters_lock:
            active += 1
            maximum_active = max(maximum_active, active)
            if active == 2:
                both_started.set()
        class BlockingProcess:
            pid = 1
            returncode = 0

            def communicate(self, *, timeout=None):
                release.wait(timeout=3)
                with counters_lock:
                    self.returncode = 0
                    nonlocal active
                    active -= 1
                return (json.dumps({"pages": [
                    {"page_number": 1, "text": "ok", "extraction_method": "selectable_text"},
                ]}), None)
        return BlockingProcess()

    monkeypatch.setattr(artifacts.subprocess, "Popen", blocking_worker)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(artifacts._extract_pdf_pages, b"%PDF-one")
        second = pool.submit(artifacts._extract_pdf_pages, b"%PDF-two")
        assert both_started.wait(timeout=2)
        with pytest.raises(artifacts.ArtifactExtractionBusy):
            artifacts._extract_pdf_pages(b"%PDF-three")
        release.set()
        assert first.result(timeout=3)[0]["text"] == "ok"
        assert second.result(timeout=3)[0]["text"] == "ok"
    assert maximum_active == 2


def test_pdf_extraction_overload_returns_retryable_api_response(monkeypatch):
    import api.v1 as versioned_api
    from api.artifacts import ArtifactExtractionBusy
    from fastapi import HTTPException

    monkeypatch.setattr(versioned_api, "_require_writer", lambda _request: None)
    monkeypatch.setattr(versioned_api.jobs, "assert_intake_capacity", lambda **_kwargs: None)
    async def busy_extractor(*_args, **_kwargs):
        raise ArtifactExtractionBusy("PDF extraction is temporarily at capacity. Retry shortly.")
    monkeypatch.setattr(versioned_api, "run_in_threadpool", busy_extractor)

    async def invoke():
        return await versioned_api.submit_artifact_intake(
            SimpleNamespace(
                headers={"content-length": "512"},
                state=SimpleNamespace(identity=SimpleNamespace(organization_id="org-a", user_id="user-a")),
            ), Response(),
            UploadFile(filename="deck.pdf", file=BytesIO(b"%PDF-test")),
            founder_name="Founder", company_name="Company", external_processing_acknowledged=True,
            sector=None, stage=None, geography=None, intent="new_company", company_id=None,
            idempotency_key="upload-request-overload",
        )

    with pytest.raises(HTTPException) as error:
        asyncio.run(invoke())
    assert error.value.status_code == 503
    assert error.value.headers["Retry-After"] == "30"


def test_intake_rate_limit_rejects_before_reading_or_parsing_pdf(monkeypatch):
    import api.v1 as versioned_api
    from api.jobs import RateLimitExceeded
    from fastapi import HTTPException

    monkeypatch.setattr(versioned_api, "_require_writer", lambda _request: None)
    monkeypatch.setattr(versioned_api.jobs, "assert_intake_capacity", lambda **_kwargs: (_ for _ in ()).throw(RateLimitExceeded(120)))
    monkeypatch.setattr(versioned_api, "run_in_threadpool", lambda *_args, **_kwargs: pytest.fail("PDF parser must not run after rate limit"))
    request = SimpleNamespace(
        headers={"content-length": "512"},
        state=SimpleNamespace(identity=SimpleNamespace(organization_id="org-a", user_id="user-a")),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(versioned_api.submit_artifact_intake(
            request, Response(), UploadFile(filename="deck.pdf", file=BytesIO(b"%PDF-test")),
            founder_name="Founder", company_name="Company", external_processing_acknowledged=True,
            sector=None, stage=None, geography=None, intent="new_company", company_id=None,
            idempotency_key="upload-request-ratelimited",
        ))
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "120"
