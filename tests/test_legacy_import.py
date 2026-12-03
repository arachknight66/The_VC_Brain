from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from api.legacy_import import ImportValidationError, build_import_plan


def _source_database(path: Path, *, missing_evidence_reference: bool = False) -> None:
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE founders (
                founder_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                company_name TEXT NOT NULL, founder_score REAL,
                last_updated_at TEXT NOT NULL, record_json TEXT NOT NULL
            );
            CREATE TABLE signals (
                signal_id TEXT PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL,
                title TEXT NOT NULL, source_url TEXT NOT NULL, query TEXT NOT NULL,
                score REAL NOT NULL, observed_at TEXT NOT NULL, status TEXT NOT NULL,
                signal_json TEXT NOT NULL
            );
            """
        )
        evidence = {
            "evidence_id": "legacy-evidence-1", "source": "web", "title": "Observation",
            "url": "https://evidence.example/item", "content": "A short observation",
            "collected_at": "2026-01-02T03:04:05+00:00", "confidence": 0.8,
            "provenance": "retrieved_observation",
        }
        record = {
            "founder_id": "legacy-founder-1", "name": "Riley Example",
            "company_name": "Example Systems", "source_channel": "inbound",
            "first_seen_at": "2025-03-01T00:00:00+00:00",
            "last_updated_at": "2026-01-02T03:04:05+00:00",
            "raw_inputs": {"sector": "Climate", "stage": "Seed", "deck_text": "Private deck text"},
            "founder_score": {"value": 72, "history": [{"timestamp": "2025-04-01", "value": 65, "context": "legacy"}]},
            "axis_scores": {}, "build_evidence": {}, "trust_claims": [{
                "claim_text": "Example claim", "confidence": 0.99,
                "evidence_category": "known_verified", "evidence_confidence": 0.8,
                "evidence_references": ([
                    {"evidence_id": "missing-evidence", "supporting_excerpt": "not stored"}
                ] if missing_evidence_reference else [
                    {"evidence_id": evidence["evidence_id"], "supporting_excerpt": "A short observation"}
                ]),
            }],
            "source_evidence": [evidence], "memo": {"summary": "Legacy memo"},
            "adversarial_view": {}, "timing": {}, "assessment_status": "completed",
        }
        connection.execute(
            "INSERT INTO founders VALUES (?,?,?,?,?,?)",
            (record["founder_id"], record["name"], record["company_name"], 72,
             record["last_updated_at"], json.dumps(record)),
        )
        signal = {
            "signal_id": "legacy-signal-1", "source": "github", "external_id": "repo-1",
            "title": "New repository", "source_url": "https://github.com/example/repo",
            "query": "climate seed", "score": 0.7, "observed_at": "2026-01-02T03:04:05+00:00",
            "status": "raw", "summary": "Repository observation", "raw_payload": {"stars": 12},
        }
        connection.execute(
            "INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?,?)",
            (signal["signal_id"], signal["source"], signal["external_id"], signal["title"],
             signal["source_url"], signal["query"], signal["score"], signal["observed_at"],
             signal["status"], json.dumps(signal)),
        )


def test_legacy_import_plan_preserves_ids_but_keeps_deck_text_out_of_results(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite"
    _source_database(source)

    plan = build_import_plan(source, source_key="old-fund", organization_id="org-a")

    assert plan.summary == {
        "founders": 1,
        "companies": 1,
        "people": 1,
        "evaluations": 2,
        "evidence": 1,
        "claims": 1,
        "signals": 1,
        "workspace_state": False,
    }
    founder = plan.founders[0]
    assert founder.source_id == "legacy-founder-1"
    assert founder.historical_scores[0]["source_id"] == "legacy-founder-1:score:0"
    assert founder.result_json["legacy_source_id"] == "legacy-founder-1"
    assert founder.result_json["trust_claims"][0]["status"] == "unverified"
    assert founder.result_json["trust_claims"][0]["legacy_metadata"]["confidence"] == 0.99
    assert founder.result_json["trust_claims"][0]["legacy_metadata"]["evidence_category"] == "known_verified"
    assert "deck_text" not in json.dumps(founder.result_json)
    assert founder.input_json["raw_inputs"]["deck_text"] == "Private deck text"
    assert plan.fingerprint == build_import_plan(source, source_key="old-fund", organization_id="org-a").fingerprint


def test_legacy_import_plan_rejects_references_to_missing_evidence(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite"
    _source_database(source, missing_evidence_reference=True)

    with pytest.raises(ImportValidationError, match="missing evidence"):
        build_import_plan(source, source_key="old-fund", organization_id="org-a")


def test_legacy_import_plan_requires_a_safe_explicit_source_key(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite"
    _source_database(source)

    with pytest.raises(ImportValidationError, match="source key"):
        build_import_plan(source, source_key="../wrong", organization_id="org-a")


def test_legacy_import_plan_rejects_an_empty_source(tmp_path: Path) -> None:
    source = tmp_path / "empty.sqlite"
    with sqlite3.connect(source) as connection:
        connection.executescript(
            """
            CREATE TABLE founders (
                founder_id TEXT PRIMARY KEY, name TEXT, company_name TEXT, record_json TEXT
            );
            CREATE TABLE signals (
                signal_id TEXT PRIMARY KEY, source TEXT, external_id TEXT, signal_json TEXT
            );
            """
        )

    with pytest.raises(ImportValidationError, match="source is empty"):
        build_import_plan(source, source_key="empty-source", organization_id="org-a")


def test_sqlite_founder_columns_are_canonical_and_person_ids_are_source_scoped(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite"
    _source_database(source)
    with sqlite3.connect(source) as connection:
        row = connection.execute("SELECT record_json FROM founders").fetchone()
        record = json.loads(row[0])
        record.update({"name": "Stale JSON Name", "company_name": "Stale JSON Company"})
        connection.execute("UPDATE founders SET record_json=?", (json.dumps(record),))

    first = build_import_plan(source, source_key="source-one", organization_id="org-a")
    second = build_import_plan(source, source_key="source-two", organization_id="org-a")

    assert first.founders[0].source["name"] == "Riley Example"
    assert first.founders[0].source["company_name"] == "Example Systems"
    assert first.founders[0].person_id != second.founders[0].person_id


def test_legacy_import_plan_rejects_malformed_score_objects(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite"
    _source_database(source)
    with sqlite3.connect(source) as connection:
        row = connection.execute("SELECT record_json FROM founders").fetchone()
        record = json.loads(row[0])
        record["founder_score"] = "not-an-object"
        connection.execute("UPDATE founders SET record_json=?", (json.dumps(record),))

    with pytest.raises(ImportValidationError, match="founder_score must be an object"):
        build_import_plan(source, source_key="old-fund", organization_id="org-a")
