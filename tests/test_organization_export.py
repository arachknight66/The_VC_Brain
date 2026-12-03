from __future__ import annotations

import io
import json
import zipfile

import pytest

from api.organization_export import build_organization_export_archive


def test_organization_export_contains_tenant_rows_and_private_artifacts_without_secrets():
    archive = build_organization_export_archive(
        organization_id="org-a",
        generated_at="2026-11-15T12:00:00+00:00",
        tables={
            "vc_organizations": [{"id": "org-a", "name": "Fund A"}],
            "vc_memberships": [{"organization_id": "org-a", "user_id": "user-1", "role": "admin"}],
            "vc_invitations": [{"organization_id": "org-a", "token_hash": "do-not-export", "invited_email": "new@example.test"}],
            "vc_artifacts": [{"organization_id": "org-a", "id": "deck-1", "object_key": "org-a/deck.pdf", "sha256": "abc"}],
        },
        private_objects={"org-a/deck.pdf": ("application/pdf", b"private deck bytes")},
    )

    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["organization_id"] == "org-a"
        assert manifest["generated_at"] == "2026-11-15T12:00:00+00:00"
        memberships = json.loads(bundle.read("data/vc_memberships.jsonl"))
        invitations = json.loads(bundle.read("data/vc_invitations.jsonl"))
        assert memberships["role"] == "admin"
        assert invitations["invited_email"] == "new@example.test"
        assert "token_hash" not in invitations
        assert bundle.read("private/0001-deck-1.pdf") == b"private deck bytes"


def test_organization_export_preserves_company_aliases_and_tracked_metric_history():
    alias = {"organization_id": "org-a", "id": "alias-1", "company_id": "company-1", "alias": "Old name"}
    metric = {"organization_id": "org-a", "id": "metric-1", "company_id": "company-1", "name": "Monthly revenue"}
    observation = {
        "organization_id": "org-a", "id": "observation-1", "metric_id": "metric-1",
        "evidence_id": "evidence-1", "value": "120.50", "review_status": "accepted",
        "review_note": "Invoice evidence checked", "threshold_crossed": True,
    }
    archive = build_organization_export_archive(
        organization_id="org-a",
        generated_at="2026-11-17T12:00:00+00:00",
        tables={
            "vc_company_aliases": [alias],
            "vc_tracked_metrics": [metric],
            "vc_metric_observations": [observation],
        },
        private_objects={},
    )

    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["tables"] == {
            "vc_company_aliases": 1,
            "vc_metric_observations": 1,
            "vc_tracked_metrics": 1,
        }
        assert json.loads(bundle.read("data/vc_company_aliases.jsonl")) == alias
        assert json.loads(bundle.read("data/vc_tracked_metrics.jsonl")) == metric
        assert json.loads(bundle.read("data/vc_metric_observations.jsonl")) == observation


def test_organization_export_rejects_tables_outside_the_export_allowlist():
    with pytest.raises(ValueError, match="unsupported export table"):
        build_organization_export_archive(
            organization_id="org-a",
            generated_at="2026-11-15T12:00:00+00:00",
            tables={"vc_platform_budget": [{"secret": "platform-wide"}]},
            private_objects={},
        )


def test_organization_export_fails_when_a_private_artifact_is_missing():
    with pytest.raises(ValueError, match="private artifact is unavailable"):
        build_organization_export_archive(
            organization_id="org-a",
            generated_at="2026-11-15T12:00:00+00:00",
            tables={"vc_artifacts": [{"organization_id": "org-a", "id": "deck-1", "object_key": "org-a/deck.pdf"}]},
            private_objects={},
        )


def test_organization_export_rejects_a_cross_tenant_row():
    with pytest.raises(ValueError, match="cross-tenant row"):
        build_organization_export_archive(
            organization_id="org-a",
            generated_at="2026-11-15T12:00:00+00:00",
            tables={"vc_companies": [{"organization_id": "org-b", "id": "company-b"}]},
            private_objects={},
        )


def test_organization_export_rejects_oversized_serialized_database_rows(monkeypatch):
    import api.organization_export as export_module

    monkeypatch.setattr(export_module, "MAX_EXPORT_DATA_BYTES", 10)
    with pytest.raises(ValueError, match="serialized tenant data exceeds"):
        build_organization_export_archive(
            organization_id="org-a",
            generated_at="2026-11-15T12:00:00+00:00",
            tables={"vc_companies": [{"organization_id": "org-a", "name": "larger than ten bytes"}]},
            private_objects={},
        )
