"""Explicit, tenant-scoped import of the legacy SQLite founder/signal stores."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import uuid
from urllib.parse import quote


class ImportValidationError(ValueError):
    pass


@dataclass(frozen=True)
class FounderImport:
    source_id: str
    source: dict
    company_id: str
    person_id: str
    evaluation_id: str
    normalized_company_name: str
    sector: str | None
    stage: str | None
    geography: str | None
    input_json: dict
    result_json: dict
    historical_scores: list[dict]
    evidence: list[dict]
    claims: list[dict]


@dataclass(frozen=True)
class SignalImport:
    source_id: str
    source: dict
    target_id: str


@dataclass(frozen=True)
class LegacyImportPlan:
    source_key: str
    organization_id: str
    fingerprint: str
    founders: list[FounderImport]
    signals: list[SignalImport]
    workspace_json: dict | None

    @property
    def summary(self) -> dict[str, int | bool]:
        return {
            "founders": len(self.founders),
            "companies": len({item.normalized_company_name for item in self.founders}),
            "people": len(self.founders),
            "evaluations": len(self.founders) + sum(len(item.historical_scores) for item in self.founders),
            "evidence": sum(len(item.evidence) for item in self.founders),
            "claims": sum(len(item.claims) for item in self.founders),
            "signals": len(self.signals),
            "workspace_state": self.workspace_json is not None,
        }


@dataclass(frozen=True)
class LegacyImportResult:
    already_imported: bool
    summary: dict[str, int | bool]


def _read_json(value: str, label: str) -> dict:
    try:
        result = json.loads(value, parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ImportValidationError(f"{label} is not valid JSON") from exc
    if not isinstance(result, dict):
        raise ImportValidationError(f"{label} must contain a JSON object")
    return result


def _stable_id(organization_id: str, kind: str, source_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"vcbrain:{organization_id}:{kind}:{source_id}"))


def _normalized_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def _timestamp(value: object, label: str, fallback: str | None = None) -> str:
    if value in (None, ""):
        if fallback is not None:
            return fallback
        raise ImportValidationError(f"{label} is missing")
    text = str(value)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ImportValidationError(f"{label} is not an ISO timestamp") from exc
    return text


def _finite_score(value: object, label: str, default: float = 0.0) -> float:
    try:
        score = float(default if value is None else value)
    except (TypeError, ValueError) as exc:
        raise ImportValidationError(f"{label} must be numeric") from exc
    if not math.isfinite(score):
        raise ImportValidationError(f"{label} must be finite")
    return score


def _fingerprint(source_key: str, organization_id: str, records: list[dict], signals: list[dict], workspace: dict | None) -> str:
    canonical = json.dumps(
        {"source_key": source_key, "organization_id": organization_id,
         "founders": records, "signals": signals, "workspace": workspace},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def build_import_plan(
    source_path: str | Path,
    *,
    source_key: str,
    organization_id: str,
    workspace_path: str | Path | None = None,
) -> LegacyImportPlan:
    """Read a legacy SQLite snapshot without writes and prepare its tenant mapping."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", source_key):
        raise ImportValidationError("source key must be 1-64 safe ASCII characters")
    if not organization_id.strip() or len(organization_id) > 128:
        raise ImportValidationError("an explicit organization id is required")

    path = Path(source_path).expanduser().resolve(strict=True)
    uri = f"file:{quote(path.as_posix(), safe='/')}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    try:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"founders", "signals"}.issubset(tables):
            raise ImportValidationError("source must contain founders and signals tables")
        founder_columns = {row[1] for row in connection.execute("PRAGMA table_info(founders)")}
        signal_columns = {row[1] for row in connection.execute("PRAGMA table_info(signals)")}
        if not {"founder_id", "name", "company_name", "record_json"}.issubset(founder_columns):
            raise ImportValidationError("founders table does not match the supported legacy schema")
        if not {"signal_id", "source", "external_id", "signal_json"}.issubset(signal_columns):
            raise ImportValidationError("signals table does not match the supported legacy schema")
        raw_founders = [dict(row) for row in connection.execute("SELECT * FROM founders ORDER BY founder_id")]
        raw_signals = [dict(row) for row in connection.execute("SELECT * FROM signals ORDER BY signal_id")]
    finally:
        connection.close()

    workspace: dict | None = None
    if workspace_path is not None:
        workspace_file = Path(workspace_path).expanduser().resolve(strict=True)
        if workspace_file.stat().st_size > 1_000_000:
            raise ImportValidationError("workspace JSON exceeds the 1 MB application limit")
        workspace = _read_json(workspace_file.read_text(encoding="utf-8"), "workspace JSON")
    if not raw_founders and not raw_signals and workspace is None:
        raise ImportValidationError("source is empty; provide records or an explicit workspace JSON")

    records: list[dict] = []
    historical_scores_by_id: dict[str, list[dict]] = {}
    for row in raw_founders:
        record = _read_json(row.get("record_json"), f"founder record {row.get('founder_id')!r}")
        source_id = str(row.get("founder_id") or record.get("founder_id") or "").strip()
        name = str(row.get("name") or record.get("name") or "").strip()
        company_name = str(row.get("company_name") or record.get("company_name") or "").strip()
        if not source_id or not name or not company_name:
            raise ImportValidationError("founder id, name, and company name are required")
        record["founder_id"] = source_id
        record["name"] = name
        record["company_name"] = company_name
        record["first_seen_at"] = _timestamp(
            record.get("first_seen_at"), f"founder {source_id!r} first_seen_at",
            str(row.get("last_updated_at") or datetime.now(timezone.utc).isoformat()),
        )
        record["last_updated_at"] = _timestamp(
            row.get("last_updated_at") or record.get("last_updated_at"),
            f"founder {source_id!r} last_updated_at", record["first_seen_at"],
        )
        score = record.get("founder_score") or {}
        if not isinstance(score, dict):
            raise ImportValidationError(f"founder {source_id!r} founder_score must be an object")
        history = score.get("history") or []
        if not isinstance(history, list):
            raise ImportValidationError(f"founder {source_id!r} score history must be a list")
        history_plans = []
        for history_index, entry in enumerate(history):
            if not isinstance(entry, dict):
                raise ImportValidationError(f"founder {source_id!r} has malformed score history")
            history_plans.append({
                "source_id": f"{source_id}:score:{history_index}",
                "id": _stable_id(organization_id, "evaluation_history",
                                 f"{source_key}:{source_id}:{history_index}"),
                "timestamp": _timestamp(entry.get("timestamp"), f"founder {source_id!r} history timestamp", record["first_seen_at"]),
                "value": _finite_score(entry.get("value"), f"founder {source_id!r} history score"),
                "context": str(entry.get("context") or "legacy_score_history"),
            })
        historical_scores_by_id[source_id] = history_plans
        evidence_items = record.get("source_evidence") or []
        if not isinstance(evidence_items, list):
            raise ImportValidationError(f"founder {source_id!r} source_evidence must be a list")
        evidence_ids: set[str] = set()
        for index, evidence in enumerate(evidence_items):
            if not isinstance(evidence, dict):
                raise ImportValidationError(f"founder {source_id!r} contains malformed evidence")
            evidence_id = str(evidence.get("evidence_id") or f"{source_id}:evidence:{index}")
            if evidence_id in evidence_ids:
                raise ImportValidationError(f"founder {source_id!r} has duplicate evidence ids")
            evidence_ids.add(evidence_id)
        claims = record.get("trust_claims") or []
        if not isinstance(claims, list):
            raise ImportValidationError(f"founder {source_id!r} trust_claims must be a list")
        for claim in claims:
            if not isinstance(claim, dict):
                raise ImportValidationError(f"founder {source_id!r} contains a malformed claim")
            for reference in claim.get("evidence_references") or []:
                if not isinstance(reference, dict) or str(reference.get("evidence_id", "")) not in evidence_ids:
                    raise ImportValidationError(f"founder {source_id!r} claim references missing evidence")
                excerpt = str(reference.get("supporting_excerpt") or "")
                matching_evidence = next(
                    (item for item in evidence_items
                     if str(item.get("evidence_id") or "") == str(reference.get("evidence_id"))),
                    None,
                )
                if matching_evidence is None or not excerpt or excerpt not in str(matching_evidence.get("content") or ""):
                    raise ImportValidationError(f"founder {source_id!r} claim has an unsupported evidence excerpt")
        records.append(record)

    signals: list[dict] = []
    for row in raw_signals:
        signal = _read_json(row.get("signal_json"), f"signal record {row.get('signal_id')!r}")
        source_id = str(row.get("signal_id") or signal.get("signal_id") or "").strip()
        source = str(row.get("source") or signal.get("source") or "").strip()
        external_id = str(row.get("external_id") or signal.get("external_id") or signal.get("source_url") or "").strip()
        title = str(row.get("title") or signal.get("title") or "").strip()
        if not source_id or not source or not external_id or not title:
            raise ImportValidationError("signal id, source, external id, and title are required")
        signal.update({"signal_id": source_id, "source": source, "external_id": external_id, "title": title})
        for field in ("source_url", "query", "observed_at", "status", "score"):
            if row.get(field) is not None:
                signal[field] = row[field]
        _finite_score(row.get("score", signal.get("score")), f"signal {source_id!r} score")
        _timestamp(row.get("observed_at", signal.get("observed_at")), f"signal {source_id!r} observed_at")
        signals.append(signal)

    fingerprint = _fingerprint(source_key, organization_id, records, signals, workspace)
    company_ids = {
        _normalized_name(record["company_name"]): _stable_id(
            organization_id, "company", _normalized_name(record["company_name"])
        )
        for record in records
    }
    founder_plans: list[FounderImport] = []
    for record in records:
        source_id = record["founder_id"]
        company_name = record["company_name"]
        normalized = _normalized_name(company_name)
        person_id = _stable_id(organization_id, "person", f"{source_key}:{source_id}")
        evaluation_id = _stable_id(organization_id, "evaluation", f"{source_key}:{fingerprint}:{source_id}")
        evidence_plans: list[dict] = []
        source_evidence_ids: dict[str, str] = {}
        for index, item in enumerate(record.get("source_evidence") or []):
            legacy_id = str(item.get("evidence_id") or f"{source_id}:evidence:{index}")
            target_id = _stable_id(organization_id, "evidence", f"{source_key}:{source_id}:{legacy_id}")
            source_evidence_ids[legacy_id] = target_id
            confidence = item.get("confidence")
            confidence = _finite_score(confidence, f"evidence {legacy_id!r} confidence") if confidence is not None else None
            if confidence is not None and not 0 <= confidence <= 1:
                confidence = None
            evidence_plans.append({
                "source_id": legacy_id, "id": target_id,
                "source_category": str(item.get("source") or "legacy_import"),
                "source_name": str(item.get("title") or item.get("source") or "Legacy observation"),
                "source_url": str(item.get("url") or "") or None,
                "excerpt": str(item.get("content") or ""),
                "observed_at": _timestamp(item.get("collected_at"), f"evidence {legacy_id!r} collected_at", record.get("last_updated_at")),
                "provenance": item.get("provenance") if item.get("provenance") in {
                    "founder_assertion", "retrieved_observation", "inference", "human_review"
                } else "inference",
                "confidence": confidence,
                "provider_payload": {"legacy_import": True, "legacy_source_id": legacy_id},
            })
        claim_plans: list[dict] = []
        for index, claim in enumerate(record.get("trust_claims") or []):
            claim_id = _stable_id(organization_id, "claim", f"{source_key}:{source_id}:{index}")
            references = []
            for reference in claim.get("evidence_references") or []:
                legacy_evidence_id = str(reference["evidence_id"])
                references.append({
                    "evidence_id": source_evidence_ids[legacy_evidence_id],
                    "supporting_excerpt": str(reference["supporting_excerpt"]),
                })
            evidence_confidence = claim.get("evidence_confidence")
            evidence_confidence = (
                _finite_score(evidence_confidence, f"claim {index} confidence")
                if evidence_confidence is not None else None
            )
            if evidence_confidence is not None and not 0 <= evidence_confidence <= 1:
                evidence_confidence = None
            claim_plans.append({
                "source_id": f"{source_id}:claim:{index}", "id": claim_id,
                "claim_text": str(claim.get("claim_text") or "Legacy claim"),
                "source_kind": "retrieved_observation" if references else "inference",
                "status": "unverified", "confidence": evidence_confidence,
                "references": references,
                # Keep historical fields for auditability, but never reuse legacy
                # verification labels as current product state.
                "legacy_metadata": {
                    key: value for key, value in claim.items()
                    if key not in {"claim_text", "evidence_references", "status", "verification_status"}
                },
            })

        raw_inputs = record.get("raw_inputs") or {}
        if not isinstance(raw_inputs, dict):
            raise ImportValidationError(f"founder {source_id!r} raw_inputs must be an object")
        safe_record = {key: value for key, value in record.items()
                       if key not in {"raw_inputs", "trust_claims", "source_evidence"}}
        if isinstance(safe_record.get("build_evidence"), dict):
            tier = safe_record["build_evidence"].get("tier")
            safe_record["build_evidence"]["tier"] = {
                "verified_working": "unverifiable",
                "verified_submitted": "public_artifact_observed",
            }.get(tier, tier)
        safe_record["source_evidence"] = [
            {key: value for key, value in item.items() if key != "content"} | {"id": item["id"]}
            for item in evidence_plans
        ]
        safe_record["trust_claims"] = [
            {"id": item["id"], "claim_text": item["claim_text"], "status": "unverified",
             "evidence_references": item["references"],
             "legacy_metadata": item["legacy_metadata"]}
            for item in claim_plans
        ]
        result_json = {
            "legacy_import": True,
            "legacy_source_id": source_id,
            "trust_claims": safe_record["trust_claims"],
            "source_evidence": [
                {"id": item["id"], "source": item["source_category"],
                 "title": item["source_name"], "url": item["source_url"],
                 "content": item["excerpt"], "collected_at": item["observed_at"],
                 "provenance": item["provenance"]}
                for item in evidence_plans
            ],
            "legacy_record": safe_record,
        }
        input_json = {
            "legacy_import": True,
            "legacy_source_key": source_key,
            "legacy_source_id": source_id,
            "raw_inputs": raw_inputs,
        }
        founder_plans.append(FounderImport(
            source_id=source_id, source=record,
            company_id=company_ids[normalized], person_id=person_id,
            evaluation_id=evaluation_id, normalized_company_name=normalized,
            sector=str(raw_inputs.get("sector") or "").strip() or None,
            stage=str(raw_inputs.get("stage") or "").strip() or None,
            geography=str(raw_inputs.get("geography") or "").strip() or None,
            input_json=input_json, result_json=result_json,
            historical_scores=historical_scores_by_id[source_id],
            evidence=evidence_plans, claims=claim_plans,
        ))

    signal_plans = [SignalImport(
        source_id=signal["signal_id"], source=signal,
        target_id=_stable_id(organization_id, "signal", f"{source_key}:{signal['signal_id']}"),
    ) for signal in signals]
    return LegacyImportPlan(source_key, organization_id, fingerprint, founder_plans, signal_plans, workspace)


def validate_import_actor(plan: LegacyImportPlan, connection, actor_user_id: str) -> None:
    """Require a current organization admin within the caller's tenant scope."""
    membership = connection.execute(
        """SELECT m.role FROM vc_memberships AS m
           JOIN vc_organizations AS o ON o.id=m.organization_id
           WHERE m.organization_id=%s AND m.user_id=%s AND m.revoked_at IS NULL AND o.deleted_at IS NULL""",
        (plan.organization_id, actor_user_id),
    ).fetchone()
    if not membership or membership[0] != "admin":
        raise ImportValidationError("only an active organization admin can import legacy records")


def apply_import_plan(plan: LegacyImportPlan, connection, actor_user_id: str) -> LegacyImportResult:
    """Apply one immutable import inside the caller's tenant-scoped transaction."""
    validate_import_actor(plan, connection, actor_user_id)

    existing = connection.execute(
        "SELECT DISTINCT source_fingerprint FROM vc_import_mappings WHERE organization_id=%s AND source_key=%s",
        (plan.organization_id, plan.source_key),
    ).fetchall()
    if existing:
        fingerprints = {row[0] for row in existing}
        if fingerprints == {plan.fingerprint}:
            return LegacyImportResult(True, plan.summary)
        raise ImportValidationError("source key was already used for different data; choose a new explicit source key")

    company_ids: dict[str, str] = {}
    for item in plan.founders:
        row = connection.execute(
            """INSERT INTO vc_companies(id,organization_id,name,normalized_name,sector,stage,geography,
                                        profile,created_by,created_at,updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)
               ON CONFLICT (organization_id,normalized_name) DO NOTHING RETURNING id""",
            (item.company_id, plan.organization_id, item.source["company_name"],
             item.normalized_company_name, item.sector, item.stage, item.geography,
             json.dumps({"legacy_import": True, "legacy_source_key": plan.source_key}),
             actor_user_id, item.source.get("first_seen_at"), item.source.get("last_updated_at")),
        ).fetchone()
        company = row[0] if row else connection.execute(
            "SELECT id FROM vc_companies WHERE organization_id=%s AND normalized_name=%s",
            (plan.organization_id, item.normalized_company_name),
        ).fetchone()[0]
        company_ids[item.normalized_company_name] = company

    for item in plan.founders:
        company_id = company_ids[item.normalized_company_name]
        profile = {
            "legacy_import": True,
            "legacy_source_id": item.source_id,
            "source_channel": item.source.get("source_channel"),
            "entity_resolution_confidence": item.source.get("entity_resolution_confidence"),
        }
        connection.execute(
            """INSERT INTO vc_people(id,organization_id,full_name,profile,created_at,updated_at)
               VALUES (%s,%s,%s,%s::jsonb,%s,%s) ON CONFLICT(id) DO NOTHING""",
            (item.person_id, plan.organization_id, item.source["name"], json.dumps(profile),
             item.source.get("first_seen_at"), item.source.get("last_updated_at")),
        )
        person_org = connection.execute("SELECT organization_id FROM vc_people WHERE id=%s", (item.person_id,)).fetchone()
        if not person_org or person_org[0] != plan.organization_id:
            raise ImportValidationError("stable person identifier is already owned by another organization")
        relationship_id = _stable_id(plan.organization_id, "company_person", f"{company_id}:{item.person_id}:founder")
        connection.execute(
            """INSERT INTO vc_company_people(id,organization_id,company_id,person_id,relationship,provenance)
               VALUES (%s,%s,%s,%s,'founder','{"legacy_import":true}'::jsonb)
               ON CONFLICT(organization_id,company_id,person_id,relationship) DO NOTHING""",
            (relationship_id, plan.organization_id, company_id, item.person_id),
        )
        run_number = connection.execute(
            "SELECT COALESCE(MAX(run_number),0)+1 FROM vc_evaluations WHERE organization_id=%s AND company_id=%s",
            (plan.organization_id, company_id),
        ).fetchone()[0]
        for historical_score in item.historical_scores:
            history_input = {
                "legacy_import": True,
                "legacy_source_key": plan.source_key,
                "legacy_source_id": item.source_id,
                "history_only": True,
            }
            history_result = {
                "legacy_import": True,
                "history_only": True,
                "legacy_score": {
                    "value": historical_score["value"],
                    "context": historical_score["context"],
                    "timestamp": historical_score["timestamp"],
                },
            }
            connection.execute(
                """INSERT INTO vc_evaluations(id,organization_id,company_id,run_number,status,input_json,
                                               result_json,model_version,prompt_version,score_formula_version,
                                               created_by,created_at,completed_at)
                   VALUES (%s,%s,%s,%s,'partial',%s::jsonb,%s::jsonb,'legacy-import',
                           'legacy-score-history-v1','legacy-unknown',%s,%s,%s)""",
                (historical_score["id"], plan.organization_id, company_id, run_number,
                 json.dumps(history_input), json.dumps(history_result), actor_user_id,
                 historical_score["timestamp"], historical_score["timestamp"]),
            )
            _record_mapping(connection, plan, "founder_score_history", historical_score["source_id"],
                            "vc_evaluations", historical_score["id"])
            run_number += 1
        completed_at = item.source.get("last_updated_at")
        connection.execute(
            """INSERT INTO vc_evaluations(id,organization_id,company_id,run_number,status,input_json,
                                           result_json,model_version,prompt_version,score_formula_version,
                                           created_by,created_at,completed_at)
               VALUES (%s,%s,%s,%s,'partial',%s::jsonb,%s::jsonb,'legacy-import','legacy-sqlite-v1',
                       'legacy-unknown',%s,%s,%s)""",
            (item.evaluation_id, plan.organization_id, company_id, run_number,
             json.dumps(item.input_json, ensure_ascii=False), json.dumps(item.result_json, ensure_ascii=False),
             actor_user_id, item.source.get("first_seen_at"), completed_at),
        )
        evidence_target_ids: dict[str, str] = {}
        for evidence in item.evidence:
            evidence_target_ids[evidence["source_id"]] = evidence["id"]
            connection.execute(
                """INSERT INTO vc_evidence(id,organization_id,evaluation_id,source_category,source_name,
                                            source_url,excerpt,observed_at,provenance,confidence,provider_payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                (evidence["id"], plan.organization_id, item.evaluation_id, evidence["source_category"],
                 evidence["source_name"], evidence["source_url"], evidence["excerpt"],
                 evidence["observed_at"], evidence["provenance"], evidence["confidence"],
                 json.dumps(evidence["provider_payload"])),
            )
            _record_mapping(connection, plan, "founder_evidence", evidence["source_id"], "vc_evidence", evidence["id"])
        for claim in item.claims:
            connection.execute(
                """INSERT INTO vc_claims(id,organization_id,evaluation_id,claim_text,source_kind,status,confidence)
                   VALUES (%s,%s,%s,%s,%s,'unverified',%s)""",
                (claim["id"], plan.organization_id, item.evaluation_id, claim["claim_text"],
                 claim["source_kind"], claim["confidence"]),
            )
            for reference in claim["references"]:
                connection.execute(
                    """INSERT INTO vc_claim_evidence(organization_id,claim_id,evidence_id,supporting_excerpt)
                       VALUES (%s,%s,%s,%s)""",
                    (plan.organization_id, claim["id"], reference["evidence_id"], reference["supporting_excerpt"]),
                )
            _record_mapping(connection, plan, "founder_claim", claim["source_id"], "vc_claims", claim["id"])
        _record_mapping(connection, plan, "founders", item.source_id, "vc_people", item.person_id)
        _record_mapping(connection, plan, "founders_company", item.source_id, "vc_companies", company_id)
        _record_mapping(connection, plan, "founders_evaluation", item.source_id, "vc_evaluations", item.evaluation_id)

    for signal in plan.signals:
        source = signal.source
        existing_signal = connection.execute(
            "SELECT id FROM vc_signals WHERE organization_id=%s AND source=%s AND external_id=%s",
            (plan.organization_id, source["source"], source["external_id"]),
        ).fetchone()
        signal_id = existing_signal[0] if existing_signal else signal.target_id
        if not existing_signal:
            connection.execute(
                """INSERT INTO vc_signals(id,organization_id,source,external_id,title,source_url,query,
                                          score,observed_at,status,summary,provider_payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                (signal_id, plan.organization_id, source["source"], source["external_id"], source["title"],
                 str(source.get("source_url") or ""), str(source.get("query") or ""),
                 _finite_score(source.get("score"), f"signal {signal.source_id!r} score"),
                 _timestamp(source.get("observed_at"), f"signal {signal.source_id!r} observed_at"),
                 str(source.get("status") or "raw"), str(source.get("summary") or ""),
                 json.dumps({"legacy_import": True, "legacy_source_id": signal.source_id,
                             "raw_payload": source.get("raw_payload") or {}}, ensure_ascii=False)),
            )
        _record_mapping(connection, plan, "signals", signal.source_id, "vc_signals", signal_id)

    if plan.workspace_json is not None:
        workspace = connection.execute(
            "SELECT state_json,version FROM vc_workspace_states WHERE organization_id=%s",
            (plan.organization_id,),
        ).fetchone()
        if workspace:
            try:
                current = json.loads(workspace[0] or "{}")
            except json.JSONDecodeError:
                current = None
            if current != {} or workspace[1] != 0:
                raise ImportValidationError("workspace already contains data; import will not overwrite it")
            connection.execute(
                """UPDATE vc_workspace_states SET state_json=%s,version=1,updated_by=%s,updated_at=now()
                   WHERE organization_id=%s AND version=0""",
                (json.dumps(plan.workspace_json, ensure_ascii=False), actor_user_id, plan.organization_id),
            )
        else:
            connection.execute(
                "INSERT INTO vc_workspace_states(organization_id,state_json,version,updated_by) VALUES (%s,%s,1,%s)",
                (plan.organization_id, json.dumps(plan.workspace_json, ensure_ascii=False), actor_user_id),
            )
        _record_mapping(connection, plan, "workspace", "workspace", "vc_workspace_states", plan.organization_id)

    audit_id = _stable_id(plan.organization_id, "legacy_import_audit", f"{plan.source_key}:{plan.fingerprint}")
    connection.execute(
        """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
           VALUES (%s,%s,%s,'imported legacy SQLite records',%s::jsonb)""",
        (audit_id, plan.organization_id, actor_user_id,
         json.dumps({"source_key": plan.source_key, "source_fingerprint": plan.fingerprint,
                     "summary": plan.summary})),
    )
    return LegacyImportResult(False, plan.summary)


def _record_mapping(connection, plan: LegacyImportPlan, source_table: str, source_id: str,
                    target_table: str, target_id: str) -> None:
    connection.execute(
        """INSERT INTO vc_import_mappings(organization_id,source_key,source_table,source_id,
                                          target_table,target_id,source_fingerprint)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (plan.organization_id, plan.source_key, source_table, source_id,
         target_table, target_id, plan.fingerprint),
    )
