#!/usr/bin/env python3
"""Dry-run or explicitly apply one encrypted-snapshot-backed legacy import."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.database import tenant_connection
from api.legacy_import import (
    ImportValidationError,
    apply_import_plan,
    build_import_plan,
    validate_import_actor,
)


def _consistent_copy(source_path: Path, temp_dir: Path, workspace_path: Path | None) -> tuple[Path, Path | None]:
    source_uri = f"{source_path.as_uri()}?mode=ro"
    source = sqlite3.connect(source_uri, uri=True)
    destination_path = temp_dir / "legacy-source.sqlite"
    destination = sqlite3.connect(destination_path)
    try:
        source.execute("PRAGMA query_only=ON")
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    destination_path.chmod(0o600)

    workspace_copy = None
    if workspace_path is not None:
        workspace_copy = temp_dir / "workspace.json"
        workspace_copy.write_bytes(workspace_path.read_bytes())
        workspace_copy.chmod(0o600)
    return destination_path, workspace_copy


def _encrypted_snapshot(
    database_copy: Path,
    workspace_copy: Path | None,
    *,
    snapshot_dir: Path,
    source_key: str,
    fingerprint: str,
    recipient: str,
    temp_dir: Path,
) -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if stat.S_IMODE(snapshot_dir.stat().st_mode) & 0o077:
        raise ImportValidationError("snapshot directory must be private (mode 0700 or stricter)")
    archive_name = f"vcbrain-import-{source_key}-{fingerprint}-{time.time_ns()}.tar.gz.gpg"
    archive_path = snapshot_dir / archive_name
    plaintext_archive = temp_dir / "rollback-snapshot.tar.gz"
    with tarfile.open(plaintext_archive, "w:gz") as archive:
        archive.add(database_copy, arcname="legacy-source.sqlite")
        if workspace_copy is not None:
            archive.add(workspace_copy, arcname="workspace.json")
    plaintext_archive.chmod(0o600)

    encrypted_tmp = snapshot_dir / f".{archive_name}.tmp"
    try:
        with plaintext_archive.open("rb") as source, encrypted_tmp.open("xb") as target:
            os.chmod(encrypted_tmp, 0o600)
            subprocess.run(
                ["gpg", "--batch", "--yes", "--no-tty", "--trust-model", "always",
                 "--recipient", recipient, "--encrypt"],
                stdin=source,
                stdout=target,
                check=True,
            )
            target.flush()
            os.fsync(target.fileno())
        os.replace(encrypted_tmp, archive_path)
        digest_state = hashlib.sha256()
        with archive_path.open("rb") as encrypted_source:
            for chunk in iter(lambda: encrypted_source.read(1024 * 1024), b""):
                digest_state.update(chunk)
        digest = digest_state.hexdigest()
        checksum_tmp = snapshot_dir / f".{archive_name}.sha256.tmp"
        checksum_tmp.write_text(f"{digest}  {archive_name}\n", encoding="utf-8")
        os.chmod(checksum_tmp, 0o600)
        os.replace(checksum_tmp, Path(f"{archive_path}.sha256"))
    except Exception:
        encrypted_tmp.unlink(missing_ok=True)
        raise
    return archive_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Legacy SQLite database path")
    parser.add_argument("--source-key", required=True, help="Stable, operator-chosen source label")
    parser.add_argument("--organization-id", required=True, help="Explicit destination organization id")
    parser.add_argument("--actor-user-id", required=True, help="Active organization admin user id")
    parser.add_argument("--workspace-json", help="Optional legacy workspace JSON object")
    parser.add_argument("--apply", action="store_true", help="Apply the import; default is dry-run")
    parser.add_argument("--snapshot-dir", help="Private directory for encrypted rollback snapshots")
    args = parser.parse_args()

    database_url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("Set VC_BRAIN_DATABASE_URL to the non-superuser runtime database connection")
    source_path = Path(args.source).expanduser().resolve(strict=True)
    workspace_path = Path(args.workspace_json).expanduser().resolve(strict=True) if args.workspace_json else None
    source_key = args.source_key

    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", source_key):
            raise ImportValidationError("source key must be 1-64 safe ASCII characters")
        if args.apply:
            recipient = os.getenv("VC_BRAIN_IMPORT_GPG_RECIPIENT", "").strip()
            if not recipient:
                parser.error("Set VC_BRAIN_IMPORT_GPG_RECIPIENT before applying an import")
            if not args.snapshot_dir:
                parser.error("--snapshot-dir is required with --apply")
            if shutil.which("gpg") is None:
                parser.error("GnuPG is required to create the encrypted rollback snapshot")
            temp_root = os.getenv("TMPDIR")
            with tempfile.TemporaryDirectory(prefix="vcbrain-legacy-import-", dir=temp_root) as temp_name:
                temp_dir = Path(temp_name)
                temp_dir.chmod(0o700)
                database_copy, workspace_copy = _consistent_copy(source_path, temp_dir, workspace_path)
                plan = build_import_plan(
                    database_copy, source_key=source_key,
                    organization_id=args.organization_id, workspace_path=workspace_copy,
                )
                with tenant_connection(plan.organization_id, args.actor_user_id) as connection:
                    validate_import_actor(plan, connection, args.actor_user_id)
                snapshot = _encrypted_snapshot(
                    database_copy, workspace_copy,
                    snapshot_dir=Path(args.snapshot_dir).expanduser().resolve(),
                    source_key=source_key, fingerprint=plan.fingerprint,
                    recipient=recipient, temp_dir=temp_dir,
                )
                with tenant_connection(plan.organization_id, args.actor_user_id) as connection:
                    result = apply_import_plan(plan, connection, args.actor_user_id)
            print(json.dumps({
                "mode": "apply", "already_imported": result.already_imported,
                "organization_id": plan.organization_id, "source_key": plan.source_key,
                "source_fingerprint": plan.fingerprint, "summary": result.summary,
                "encrypted_snapshot": str(snapshot),
            }, sort_keys=True))
            return

        plan = build_import_plan(
            source_path, source_key=source_key, organization_id=args.organization_id,
            workspace_path=workspace_path,
        )
        with tenant_connection(plan.organization_id, args.actor_user_id) as connection:
            validate_import_actor(plan, connection, args.actor_user_id)
            existing = connection.execute(
                """SELECT DISTINCT source_fingerprint FROM vc_import_mappings
                   WHERE organization_id=%s AND source_key=%s""",
                (plan.organization_id, plan.source_key),
            ).fetchall()
        if existing and {row[0] for row in existing} != {plan.fingerprint}:
            raise ImportValidationError("source key was already used for different data; choose a new explicit source key")
        print(json.dumps({
            "mode": "dry-run", "already_imported": bool(existing),
            "organization_id": plan.organization_id, "source_key": plan.source_key,
            "source_fingerprint": plan.fingerprint, "summary": plan.summary,
        }, sort_keys=True))
    except (ImportValidationError, OSError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
