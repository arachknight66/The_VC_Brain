from __future__ import annotations

import hashlib
import io
import json
import tarfile

import pytest

from api.storage_backup import restore_artifact_tar, validate_artifact_tar, write_artifact_tar


class MemoryStorage:
    def __init__(self, objects: dict[str, tuple[bytes, str]]):
        self.objects = objects
        self.uploaded: list[tuple[str, bytes, str]] = []

    def download(self, key: str, *, max_bytes: int):
        content = self.objects[key][0]
        assert len(content) <= max_bytes
        return content

    def upload(self, key: str, content: bytes, content_type: str):
        self.uploaded.append((key, content, content_type))


def _entry(key: str, data: bytes, sha: str | None = None):
    return {
        "object_key": key,
        "byte_size": len(data),
        "sha256": sha if sha is not None else hashlib.sha256(data).hexdigest(),
        "content_type": "application/pdf",
        "original_filename": "pitch.pdf",
    }


def test_private_storage_archive_validates_and_restores_manifest_objects():
    data = b"private deck bytes"
    source_storage = MemoryStorage({"tenant/decks/deck.pdf": (data, "application/pdf")})
    archive = io.BytesIO()
    write_artifact_tar(
        [_entry("tenant/decks/deck.pdf", data)], source_storage, archive,
        bucket="private-decks", max_total_bytes=1024,
    )

    manifest = validate_artifact_tar(io.BytesIO(archive.getvalue()), bucket="private-decks", max_total_bytes=1024)
    target = MemoryStorage({})
    result = restore_artifact_tar(
        io.BytesIO(archive.getvalue()), target, bucket="private-decks", max_total_bytes=1024,
    )

    assert manifest["format"] == "vc-brain-private-decks-v1"
    assert result == {"objects_restored": 1, "bytes_restored": len(data)}
    assert target.uploaded == [("tenant/decks/deck.pdf", data, "application/pdf")]


def test_private_storage_archive_rejects_tampering_before_restore():
    data = b"private deck bytes"
    storage = MemoryStorage({"tenant/decks/deck.pdf": (data, "application/pdf")})
    archive = io.BytesIO()
    write_artifact_tar([_entry("tenant/decks/deck.pdf", data)], storage, archive,
                       bucket="private-decks", max_total_bytes=1024)
    altered = archive.getvalue().replace(data, b"Private deck bytes")
    target = MemoryStorage({})

    with pytest.raises(ValueError, match="checksum"):
        validate_artifact_tar(io.BytesIO(altered), bucket="private-decks", max_total_bytes=1024)
    assert target.uploaded == []


def test_restore_validates_every_object_before_uploading_any(monkeypatch):
    first = b"first deck"
    second = b"second deck"
    storage = MemoryStorage({
        "tenant/decks/a.pdf": (first, "application/pdf"),
        "tenant/decks/b.pdf": (second, "application/pdf"),
    })
    archive = io.BytesIO()
    write_artifact_tar(
        [_entry("tenant/decks/a.pdf", first), _entry("tenant/decks/b.pdf", second)],
        storage, archive, bucket="private-decks", max_total_bytes=1024,
    )
    damaged = archive.getvalue().replace(second, b"Second deck")
    target = MemoryStorage({})

    with pytest.raises(ValueError, match="checksum"):
        restore_artifact_tar(
            io.BytesIO(damaged), target, bucket="private-decks", max_total_bytes=1024,
        )

    assert target.uploaded == []


def test_private_storage_archive_rejects_wrong_bucket_and_traversal_paths():
    data = b"private deck bytes"
    source_storage = MemoryStorage({"tenant/decks/deck.pdf": (data, "application/pdf")})
    archive = io.BytesIO()
    write_artifact_tar([_entry("tenant/decks/deck.pdf", data)], source_storage, archive,
                       bucket="private-decks", max_total_bytes=1024)
    with pytest.raises(ValueError, match="bucket"):
        validate_artifact_tar(io.BytesIO(archive.getvalue()), bucket="another-bucket", max_total_bytes=1024)

    malicious = io.BytesIO()
    with tarfile.open(fileobj=malicious, mode="w") as tar:
        manifest = json.dumps({
            "format": "vc-brain-private-decks-v1", "bucket": "private-decks",
            "objects": [{**_entry("../escape.pdf", data), "sha256": hashlib.sha256(data).hexdigest()}],
        }).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest)
        tar.addfile(info, io.BytesIO(manifest))
    with pytest.raises(ValueError, match="invalid storage object key"):
        validate_artifact_tar(io.BytesIO(malicious.getvalue()), bucket="private-decks", max_total_bytes=1024)


@pytest.mark.parametrize("objects", [None, "not-a-list"])
def test_private_storage_archive_rejects_malformed_manifest_objects(objects):
    malformed = io.BytesIO()
    manifest = json.dumps({
        "format": "vc-brain-private-decks-v1",
        "bucket": "private-decks",
        "objects": objects,
    }).encode()
    with tarfile.open(fileobj=malformed, mode="w") as tar:
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest)
        tar.addfile(info, io.BytesIO(manifest))

    with pytest.raises(ValueError, match="objects must be a list"):
        validate_artifact_tar(io.BytesIO(malformed.getvalue()), bucket="private-decks", max_total_bytes=1024)


def test_private_storage_backup_computes_missing_hash_and_enforces_total_cap():
    data = b"unlinked object"
    storage = MemoryStorage({"tenant/decks/orphan.pdf": (data, "application/pdf")})
    archive = io.BytesIO()
    write_artifact_tar([_entry("tenant/decks/orphan.pdf", data, sha=None) | {"sha256": None}], storage,
                       archive, bucket="private-decks", max_total_bytes=1024)
    manifest = validate_artifact_tar(io.BytesIO(archive.getvalue()), bucket="private-decks", max_total_bytes=1024)
    assert manifest["objects"][0]["sha256"] == hashlib.sha256(data).hexdigest()
    with pytest.raises(ValueError, match="total byte limit"):
        write_artifact_tar([_entry("tenant/decks/orphan.pdf", data)], storage,
                           io.BytesIO(), bucket="private-decks", max_total_bytes=1)
