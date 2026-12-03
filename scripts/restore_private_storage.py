#!/usr/bin/env python3
"""Restore a GPG integrity-protected archive into the configured private deck bucket."""
from __future__ import annotations

import argparse
import hashlib
import hmac
from pathlib import Path
import subprocess
import sys
import tempfile
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.private_storage import PrivateStorageError, SupabasePrivateStorage
from api.storage_backup import restore_artifact_tar, validate_artifact_tar


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _decrypt_pass(archive_path: Path, storage: SupabasePrivateStorage | None, *, bucket: str, max_total_bytes: int) -> dict:
    with archive_path.open("rb") as encrypted, tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen(
            ["gpg", "--batch", "--no-tty", "--decrypt"],
            stdin=encrypted, stdout=subprocess.PIPE, stderr=stderr,
        )
        assert process.stdout is not None
        try:
            if storage is None:
                result = validate_artifact_tar(process.stdout, bucket=bucket, max_total_bytes=max_total_bytes)
            else:
                result = restore_artifact_tar(process.stdout, storage, bucket=bucket, max_total_bytes=max_total_bytes)
        except BaseException:
            process.stdout.close()
            process.wait()
            raise
        process.stdout.close()
        if process.wait() != 0:
            stderr.seek(0)
            raise RuntimeError(f"GPG integrity/decryption failed: {stderr.read().decode(errors='replace')[-1000:]}")
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--max-total-bytes", type=int, default=10 * 1024**3)
    parser.add_argument("--confirm-restore", action="store_true", help="allow verified objects to be upserted into the configured bucket")
    args = parser.parse_args()
    if args.max_total_bytes <= 0:
        raise SystemExit("--max-total-bytes must be positive")
    if not args.confirm_restore:
        raise SystemExit("Refusing to write storage objects without --confirm-restore")
    archive_path = args.archive
    checksum_path = archive_path.with_suffix(archive_path.suffix + ".sha256")
    if not archive_path.is_file() or not checksum_path.is_file():
        raise SystemExit("Encrypted archive and its .sha256 sidecar are both required")
    try:
        expected, sidecar_name = checksum_path.read_text(encoding="ascii").strip().split(None, 1)
    except (OSError, UnicodeError, ValueError) as exc:
        raise SystemExit("Backup checksum sidecar is malformed") from exc
    if (
        sidecar_name.lstrip("*") != archive_path.name
        or len(expected) != 64
        or not hmac.compare_digest(expected.lower(), _digest(archive_path))
    ):
        raise SystemExit("Encrypted backup checksum mismatch")
    try:
        storage = SupabasePrivateStorage.from_environment()
        storage._require_private_bucket()
        # First pass validates GPG message integrity, archive structure, every object
        # size, path, and SHA-256 before any target object is written.
        manifest = _decrypt_pass(archive_path, None, bucket=storage.bucket, max_total_bytes=args.max_total_bytes)
        expected_keys = {item["object_key"] for item in manifest["objects"]}
        target_keys = {item["object_key"] for item in storage.list_objects()}
        extras = target_keys - expected_keys
        if extras:
            raise ValueError("Target bucket contains objects absent from this archive; use a clean recovery bucket")
        result = _decrypt_pass(archive_path, storage, bucket=storage.bucket, max_total_bytes=args.max_total_bytes)
    except (OSError, ValueError, RuntimeError, PrivateStorageError, tarfile.TarError) as exc:
        raise SystemExit(f"Private storage restore failed: {exc}") from exc
    print(f"Restored {result['objects_restored']} private objects ({result['bytes_restored']} bytes) into bucket {storage.bucket!r}")


if __name__ == "__main__":
    main()
