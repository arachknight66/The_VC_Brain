#!/usr/bin/env python3
"""Exercise the legacy importer against a real PostgreSQL tenant and GPG key."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.database import tenant_connection


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def main() -> None:
    database_url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("Set VC_BRAIN_DATABASE_URL to the restricted PostgreSQL runtime connection")
    source_before = None
    with tempfile.TemporaryDirectory(prefix="vcbrain-import-smoke-") as temp_name:
        root = Path(temp_name)
        root.chmod(0o700)
        source = root / "legacy.sqlite"
        workspace = root / "workspace.json"
        snapshot_dir = root / "snapshots"
        snapshot_dir.mkdir(mode=0o700)
        workspace.write_text('{"saved_views":[{"name":"Legacy view"}]}', encoding="utf-8")
        record = {
            "founder_id": "legacy-smoke-founder",
            "name": "Legacy Example Founder",
            "company_name": "Legacy Example Company",
            "source_channel": "inbound",
            "first_seen_at": "2025-01-01T00:00:00+00:00",
            "last_updated_at": "2026-01-01T00:00:00+00:00",
            "raw_inputs": {"sector": "Climate", "stage": "Seed", "deck_text": "PRIVATE LEGACY DECK TEXT"},
            "founder_score": {"value": 71, "history": [
                {"timestamp": "2025-06-01T00:00:00+00:00", "value": 63, "context": "legacy baseline"}
            ]},
            "axis_scores": {},
            "build_evidence": {"tier": "verified_working"},
            "trust_claims": [{
                "claim_text": "Legacy claim",
                "confidence": 0.99,
                "evidence_category": "known_verified",
                "evidence_confidence": 0.75,
                "evidence_references": [{
                    "evidence_id": "legacy-smoke-evidence",
                    "supporting_excerpt": "A grounded excerpt",
                }],
            }],
            "source_evidence": [{
                "evidence_id": "legacy-smoke-evidence",
                "source": "public_web",
                "title": "Public observation",
                "url": "https://example.invalid/source",
                "content": "A grounded excerpt from a historical source.",
                "collected_at": "2025-12-31T00:00:00+00:00",
                "provenance": "retrieved_observation",
                "confidence": 0.75,
            }],
            "memo": {"summary": "Historical memo"},
            "adversarial_view": {"bear_case_summary": "Historical counterview"},
            "timing": {},
            "assessment_status": "completed",
        }
        signal = {
            "signal_id": "legacy-smoke-signal",
            "source": "github",
            "external_id": "legacy-repo-1",
            "title": "Legacy signal",
            "source_url": "https://example.invalid/repo",
            "query": "climate seed",
            "score": 0.6,
            "observed_at": "2025-12-31T00:00:00+00:00",
            "status": "raw",
            "summary": "Historical signal",
            "raw_payload": {"stars": 4},
        }
        with sqlite3.connect(source) as connection:
            connection.executescript(
                """CREATE TABLE founders(founder_id TEXT PRIMARY KEY,name TEXT NOT NULL,
                   company_name TEXT NOT NULL,founder_score REAL,last_updated_at TEXT NOT NULL,record_json TEXT NOT NULL);
                   CREATE TABLE signals(signal_id TEXT PRIMARY KEY,source TEXT NOT NULL,external_id TEXT NOT NULL,
                   title TEXT NOT NULL,source_url TEXT NOT NULL,query TEXT NOT NULL,score REAL NOT NULL,
                   observed_at TEXT NOT NULL,status TEXT NOT NULL,signal_json TEXT NOT NULL);"""
            )
            connection.execute("INSERT INTO founders VALUES (?,?,?,?,?,?)", (
                record["founder_id"], record["name"], record["company_name"], 71,
                record["last_updated_at"], json.dumps(record),
            ))
            connection.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?,?)", (
                signal["signal_id"], signal["source"], signal["external_id"], signal["title"],
                signal["source_url"], signal["query"], signal["score"], signal["observed_at"],
                signal["status"], json.dumps(signal),
            ))
        source_before = hashlib.sha256(source.read_bytes()).hexdigest()

        gpg_home = root / "gnupg"
        gpg_home.mkdir(mode=0o700)
        subprocess.run([
            "gpg", "--homedir", str(gpg_home), "--batch", "--passphrase", "",
            "--quick-generate-key", "VC Brain import smoke <import-smoke@example.invalid>",
            "rsa2048", "encr", "1d",
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        key_listing = subprocess.run([
            "gpg", "--homedir", str(gpg_home), "--batch", "--with-colons", "--list-keys",
        ], check=True, capture_output=True, text=True).stdout
        recipient = next(line.split(":")[9] for line in key_listing.splitlines() if line.startswith("fpr:"))
        env = os.environ | {
            "GNUPGHOME": str(gpg_home),
            "VC_BRAIN_DATABASE_URL": database_url,
            "VC_BRAIN_IMPORT_GPG_RECIPIENT": recipient,
        }
        command = [
            sys.executable, str(Path(__file__).with_name("import_legacy_sqlite.py")),
            "--source", str(source), "--workspace-json", str(workspace),
            "--source-key", "ci-legacy-fixture", "--organization-id", "smoke-org-a",
            "--actor-user-id", "smoke-user-a",
        ]
        dry_run = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
        dry_result = json.loads(dry_run.stdout)
        assert dry_result["mode"] == "dry-run"
        assert dry_result["summary"]["evaluations"] == 2
        assert dry_result["summary"]["signals"] == 1

        applied = subprocess.run(
            command + ["--apply", "--snapshot-dir", str(snapshot_dir)],
            env=env, check=True, capture_output=True, text=True,
        )
        apply_result = json.loads(applied.stdout)
        assert not apply_result["already_imported"]
        encrypted_snapshot = Path(apply_result["encrypted_snapshot"])
        assert encrypted_snapshot.is_file() and encrypted_snapshot.stat().st_mode & 0o077 == 0
        assert Path(f"{encrypted_snapshot}.sha256").is_file()
        digest = hashlib.sha256(encrypted_snapshot.read_bytes()).hexdigest()
        assert Path(f"{encrypted_snapshot}.sha256").read_text(encoding="utf-8").split()[0] == digest
        decrypted = subprocess.run([
            "gpg", "--homedir", str(gpg_home), "--batch", "--decrypt", str(encrypted_snapshot),
        ], check=True, capture_output=True)
        archive_path = root / "snapshot.tar.gz"
        archive_path.write_bytes(decrypted.stdout)
        with tarfile.open(archive_path, "r:gz") as archive:
            assert set(archive.getnames()) == {"legacy-source.sqlite", "workspace.json"}

        rerun = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
        assert json.loads(rerun.stdout)["already_imported"]
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_before

    with tenant_connection("smoke-org-a", "smoke-user-a") as connection:
        company = connection.execute(
            "SELECT id FROM vc_companies WHERE organization_id=%s AND normalized_name=%s",
            ("smoke-org-a", "legacy example company"),
        ).fetchone()
        assert company
        company_id = company[0]
        evaluations = connection.execute(
            """SELECT id,status,input_json,result_json FROM vc_evaluations
               WHERE organization_id=%s AND company_id=%s ORDER BY run_number""",
            ("smoke-org-a", company_id),
        ).fetchall()
        assert len(evaluations) == 2 and all(row[1] == "partial" for row in evaluations)
        final_evaluation_id = evaluations[-1][0]
        final_input, final_result = _json(evaluations[-1][2]), _json(evaluations[-1][3])
        assert final_input["raw_inputs"]["deck_text"] == "PRIVATE LEGACY DECK TEXT"
        assert "PRIVATE LEGACY DECK TEXT" not in json.dumps(final_result)
        assert final_result["trust_claims"][0]["status"] == "unverified"
        assert final_result["trust_claims"][0]["legacy_metadata"]["confidence"] == 0.99
        assert final_result["trust_claims"][0]["legacy_metadata"]["evidence_category"] == "known_verified"
        assert final_result["legacy_record"]["build_evidence"]["tier"] == "unverifiable"
        evidence = connection.execute(
            "SELECT id FROM vc_evidence WHERE organization_id=%s AND evaluation_id=%s",
            ("smoke-org-a", final_evaluation_id),
        ).fetchall()
        assert len(evidence) == 1
        claim = connection.execute(
            """SELECT c.id,c.status,count(ce.evidence_id) FROM vc_claims AS c
               LEFT JOIN vc_claim_evidence AS ce ON ce.claim_id=c.id
               WHERE c.organization_id=%s AND c.evaluation_id=%s GROUP BY c.id,c.status""",
            ("smoke-org-a", final_evaluation_id),
        ).fetchone()
        assert claim and claim[1] == "unverified" and claim[2] == 1
        imported_signal = connection.execute(
            "SELECT count(*) FROM vc_signals WHERE organization_id=%s AND external_id='legacy-repo-1'",
            ("smoke-org-a",),
        ).fetchone()[0]
        assert imported_signal == 1
        state = connection.execute(
            "SELECT state_json,version FROM vc_workspace_states WHERE organization_id=%s",
            ("smoke-org-a",),
        ).fetchone()
        assert _json(state[0]) == {"saved_views": [{"name": "Legacy view"}]} and state[1] == 1
        mappings = connection.execute(
            "SELECT count(*) FROM vc_import_mappings WHERE organization_id=%s AND source_key=%s",
            ("smoke-org-a", "ci-legacy-fixture"),
        ).fetchone()[0]
        assert mappings == 8

    with tenant_connection("smoke-org-b", "smoke-user-b") as connection:
        hidden = connection.execute(
            "SELECT count(*) FROM vc_companies WHERE normalized_name='legacy example company'"
        ).fetchone()[0]
        assert hidden == 0
    print("Legacy import smoke passed: scoped import, history, signal, workspace, evidence, idempotency, and encrypted snapshot")


if __name__ == "__main__":
    main()
