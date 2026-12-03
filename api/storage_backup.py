"""Encrypted archive primitives for the dedicated private deck bucket."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import re
import tarfile
import tempfile
from datetime import datetime, timezone
from typing import BinaryIO, Callable

from api.artifacts import MAX_ARTIFACT_BYTES
from api.private_storage import PrivateStorageError, SupabasePrivateStorage

MANIFEST_NAME = "manifest.json"
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _safe_key(value: object) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 1024 or value.startswith("/"):
        raise ValueError("Backup contains an invalid storage object key")
    if any(part in {"", ".", ".."} for part in value.split("/")) or "\\" in value:
        raise ValueError("Backup contains an invalid storage object key")
    return value


def _normalize_entries(entries: list[dict], *, allow_missing_sha: bool = False) -> list[dict]:
    normalized = []
    seen = set()
    for entry in entries:
        key = _safe_key(entry.get("object_key"))
        if key in seen:
            raise ValueError("Database contains duplicate object keys; refusing an ambiguous backup")
        seen.add(key)
        size = entry.get("byte_size")
        digest = entry.get("sha256")
        content_type = entry.get("content_type")
        if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= MAX_ARTIFACT_BYTES:
            raise ValueError(f"Artifact {key!r} has an invalid stored size")
        if digest is None and allow_missing_sha:
            pass
        elif not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            raise ValueError(f"Artifact {key!r} has an invalid stored checksum")
        if not isinstance(content_type, str) or not content_type.strip() or len(content_type) > 200:
            raise ValueError(f"Artifact {key!r} has an invalid content type")
        normalized.append({
            "object_key": key, "byte_size": size, "sha256": digest,
            "content_type": content_type,
            "original_filename": str(entry.get("original_filename", ""))[:255],
        })
    return sorted(normalized, key=lambda item: item["object_key"])


def write_artifact_tar(
    entries: list[dict], storage: SupabasePrivateStorage, output: BinaryIO,
    *, bucket: str, max_total_bytes: int,
) -> int:
    """Write a checked tar stream; caller must encrypt output before it reaches disk."""
    items = _normalize_entries(entries, allow_missing_sha=True)
    total = sum(item["byte_size"] for item in items)
    if total > max_total_bytes:
        raise ValueError("Artifact backup exceeds the configured total byte limit")
    for item in items:
        if item["sha256"] is None:
            data = storage.download(item["object_key"], max_bytes=MAX_ARTIFACT_BYTES)
            if len(data) != item["byte_size"]:
                raise ValueError(f"Stored object size does not match its listing: {item['object_key']}")
            item["sha256"] = hashlib.sha256(data).hexdigest()
    manifest = {
        "format": "vc-brain-private-decks-v1",
        "bucket": bucket,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "objects": items,
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise ValueError("Artifact manifest exceeds the supported size")
    with tarfile.open(fileobj=output, mode="w|") as archive:
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(manifest_bytes)
        info.mode = 0o600
        archive.addfile(info, io.BytesIO(manifest_bytes))
        for item in items:
            data = storage.download(item["object_key"], max_bytes=MAX_ARTIFACT_BYTES)
            digest = hashlib.sha256(data).hexdigest()
            if len(data) != item["byte_size"] or (item["sha256"] and digest != item["sha256"]):
                raise ValueError(f"Stored object failed its database size/checksum check: {item['object_key']}")
            item["sha256"] = digest
            info = tarfile.TarInfo(f"objects/{item['object_key']}")
            info.size = len(data)
            info.mode = 0o600
            archive.addfile(info, io.BytesIO(data))
    return total


def _read_and_validate_tar(
    source: BinaryIO, *, bucket: str, max_total_bytes: int,
    on_object: Callable[[dict, bytes], None] | None = None,
) -> dict:
    with tarfile.open(fileobj=source, mode="r|") as archive:
        first = archive.next()
        if first is None or first.name != MANIFEST_NAME or not first.isfile() or first.size > MAX_MANIFEST_BYTES:
            raise ValueError("Backup manifest is missing or invalid")
        manifest_file = archive.extractfile(first)
        if manifest_file is None:
            raise ValueError("Backup manifest cannot be read")
        try:
            manifest = json.loads(manifest_file.read(MAX_MANIFEST_BYTES + 1))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Backup manifest is malformed") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != "vc-brain-private-decks-v1":
            raise ValueError("Unsupported private storage backup format")
        if manifest.get("bucket") != bucket:
            raise ValueError("Backup bucket does not match the configured target bucket")
        objects = manifest.get("objects")
        if not isinstance(objects, list):
            raise ValueError("Backup manifest objects must be a list")
        items = _normalize_entries(objects)
        total = sum(item["byte_size"] for item in items)
        if total > max_total_bytes:
            raise ValueError("Backup exceeds the configured total byte limit")
        expected_names = {f"objects/{item['object_key']}": item for item in items}
        observed = set()
        while True:
            member = archive.next()
            if member is None:
                break
            if not member.isfile() or member.name not in expected_names or member.name in observed:
                raise ValueError("Backup contains an unexpected, duplicate, or non-file archive member")
            item = expected_names[member.name]
            if member.size != item["byte_size"] or member.size > MAX_ARTIFACT_BYTES:
                raise ValueError(f"Backup object size does not match its manifest: {item['object_key']}")
            file_obj = archive.extractfile(member)
            if file_obj is None:
                raise ValueError("Backup object cannot be read")
            data = file_obj.read(MAX_ARTIFACT_BYTES + 1)
            if len(data) != member.size or hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError(f"Backup object checksum does not match its manifest: {item['object_key']}")
            observed.add(member.name)
            if on_object is not None:
                on_object(item, data)
        if observed != set(expected_names):
            raise ValueError("Backup is missing one or more manifest objects")
        return manifest


def validate_artifact_tar(source: BinaryIO, *, bucket: str, max_total_bytes: int) -> dict:
    """Validate archive structure and all object hashes without mutating a bucket."""
    return _read_and_validate_tar(source, bucket=bucket, max_total_bytes=max_total_bytes)


def restore_artifact_tar(
    source: BinaryIO, storage: SupabasePrivateStorage, *, bucket: str,
    max_total_bytes: int,
) -> dict:
    objects_restored = 0
    bytes_restored = 0

    # Validate the complete archive before making any changes to the bucket.
    # Keep large backups off the Python heap while supporting non-seekable input.
    staged = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        shutil.copyfileobj(source, staged)
        staged.seek(0)
        _read_and_validate_tar(staged, bucket=bucket, max_total_bytes=max_total_bytes)
        staged.seek(0)

        def _upload(item: dict, data: bytes) -> None:
            nonlocal objects_restored, bytes_restored
            storage.upload(item["object_key"], data, item["content_type"])
            objects_restored += 1
            bytes_restored += len(data)

        _read_and_validate_tar(staged, bucket=bucket, max_total_bytes=max_total_bytes, on_object=_upload)
    finally:
        staged.close()
    return {"objects_restored": objects_restored, "bytes_restored": bytes_restored}
