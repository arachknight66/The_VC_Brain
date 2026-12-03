#!/usr/bin/env python3
"""Create a GPG-encrypted archive of a dedicated private deck bucket."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.private_storage import PrivateStorageError, SupabasePrivateStorage
from api.storage_backup import write_artifact_tar


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default=os.getenv("VC_BRAIN_BACKUP_DIR", "backups"))
    parser.add_argument("--max-total-bytes", type=int, default=10 * 1024**3)
    args = parser.parse_args()
    if args.max_total_bytes <= 0:
        raise SystemExit("--max-total-bytes must be positive")
    database_url = os.getenv("VC_BRAIN_BACKUP_DATABASE_URL", "").strip()
    recipient = os.getenv("VC_BRAIN_BACKUP_GPG_RECIPIENT", "").strip()
    if not database_url or not recipient:
        raise SystemExit("Set VC_BRAIN_BACKUP_DATABASE_URL and VC_BRAIN_BACKUP_GPG_RECIPIENT")
    try:
        import psycopg
    except ImportError as exc:
        raise SystemExit("Install requirements-api.txt before running private object backups") from exc

    storage = SupabasePrivateStorage.from_environment()
    storage._require_private_bucket()
    bucket = storage.bucket
    try:
        with psycopg.connect(database_url, connect_timeout=10) as connection:
            rows = connection.execute(
                """SELECT object_key, byte_size, sha256, content_type, original_filename
                   FROM vc_artifacts WHERE artifact_type='pitch_deck' ORDER BY object_key"""
            ).fetchall()
    except psycopg.Error:
        raise SystemExit("Could not read artifact metadata from the configured backup database") from None
    database_entries = [
        {"object_key": row[0], "byte_size": row[1], "sha256": row[2],
         "content_type": row[3], "original_filename": row[4]}
        for row in rows
    ]
    linked = {entry["object_key"]: entry for entry in database_entries}
    listed = storage.list_objects()
    listed_keys = {entry["object_key"] for entry in listed}
    missing = set(linked) - listed_keys
    if missing:
        raise SystemExit(f"Database references {len(missing)} object(s) missing from the private bucket; refusing an incomplete backup")
    entries = []
    orphan_count = 0
    for stored in listed:
        key = stored["object_key"]
        if key in linked:
            entry = linked[key]
            listed_size = stored["metadata"].get("size")
            if listed_size is not None and int(listed_size) != entry["byte_size"]:
                raise SystemExit(f"Storage metadata size disagrees with the database for {key!r}")
            entries.append(entry)
        else:
            metadata = stored["metadata"]
            try:
                size = int(metadata["size"])
            except (KeyError, TypeError, ValueError) as exc:
                raise SystemExit(f"Unlinked storage object has no usable size metadata: {key!r}") from exc
            if size < 0 or size > 10 * 1024 * 1024:
                raise SystemExit(f"Unlinked storage object exceeds the 10 MB application limit: {key!r}")
            content_type = metadata.get("mimetype", "application/octet-stream")
            entries.append({"object_key": key, "byte_size": size, "sha256": None,
                            "content_type": content_type, "original_filename": ""})
            orphan_count += 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output_dir, 0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    archive_path = output_dir / f"vcbrain-decks-{stamp}.tar.gpg"
    fd, temporary_name = tempfile.mkstemp(prefix=".vcbrain-decks-", suffix=".partial", dir=output_dir)
    temporary_path = Path(temporary_name)
    os.fchmod(fd, 0o600)
    try:
        with os.fdopen(fd, "wb") as encrypted, tempfile.TemporaryFile() as stderr:
            process = subprocess.Popen(
                ["gpg", "--batch", "--yes", "--no-tty", "--trust-model", "always", "--recipient", recipient, "--encrypt"],
                stdin=subprocess.PIPE, stdout=encrypted, stderr=stderr,
            )
            assert process.stdin is not None
            try:
                total = write_artifact_tar(entries, storage, process.stdin, bucket=bucket, max_total_bytes=args.max_total_bytes)
            except BaseException:
                process.stdin.close()
                process.wait()
                raise
            process.stdin.close()
            if process.wait() != 0:
                stderr.seek(0)
                raise RuntimeError(f"GPG encryption failed: {stderr.read().decode(errors='replace')[-1000:]}")
        digest_builder = hashlib.sha256()
        with temporary_path.open("rb") as encrypted_file:
            for chunk in iter(lambda: encrypted_file.read(1024 * 1024), b""):
                digest_builder.update(chunk)
        digest = digest_builder.hexdigest()
        if temporary_path.stat().st_size == 0:
            raise RuntimeError("Encrypted object backup is empty")
        temporary_path.replace(archive_path)
        checksum_temp = archive_path.with_suffix(archive_path.suffix + ".sha256.tmp")
        checksum_temp.write_text(f"{digest}  {archive_path.name}\n", encoding="ascii")
        os.chmod(checksum_temp, 0o600)
        checksum_temp.replace(archive_path.with_suffix(archive_path.suffix + ".sha256"))
    except (OSError, ValueError, RuntimeError, PrivateStorageError) as exc:
        temporary_path.unlink(missing_ok=True)
        raise SystemExit(f"Private storage backup failed: {exc}") from exc
    print(f"Encrypted private-object backup created: {archive_path} ({len(entries)} objects, {total} bytes; {orphan_count} unreferenced objects included)")


if __name__ == "__main__":
    main()
