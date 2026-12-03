-- Persist private organization export metadata and include unexpired exports
-- in existing platform/tenant storage reservations.
BEGIN;

CREATE TABLE vc_organization_exports (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_id text NOT NULL,
    created_by text NOT NULL REFERENCES vc_users(id),
    object_key text,
    byte_size bigint,
    sha256 text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    expires_at timestamptz,
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, job_id),
    FOREIGN KEY (organization_id, job_id) REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE,
    CHECK (
      (object_key IS NULL AND byte_size IS NULL AND sha256 IS NULL AND completed_at IS NULL AND expires_at IS NULL)
      OR (object_key IS NOT NULL AND byte_size BETWEEN 1 AND 104857600 AND sha256 ~ '^[0-9a-f]{64}$'
          AND completed_at IS NOT NULL AND expires_at > completed_at)
    )
);
CREATE INDEX vc_organization_exports_expiry_idx ON vc_organization_exports (expires_at)
    WHERE expires_at IS NOT NULL;
ALTER TABLE vc_organization_exports ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_organization_exports FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_organization_exports
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

-- An administrator may export the complete tenant audit trail. Ordinary
-- members retain the existing actor-only audit visibility policy.
CREATE POLICY vc_audit_admin_read_policy ON vc_audit_events FOR SELECT
    USING (
      organization_id = current_setting('app.organization_id', true)
      AND EXISTS (
        SELECT 1 FROM vc_memberships AS membership
        WHERE membership.organization_id = current_setting('app.organization_id', true)
          AND membership.user_id = current_setting('app.user_id', true)
          AND membership.role = 'admin'
      )
    );

ALTER TABLE vc_storage_reservations DROP CONSTRAINT vc_storage_reservations_byte_size_check;
ALTER TABLE vc_storage_reservations ADD CONSTRAINT vc_storage_reservations_byte_size_check
    CHECK (byte_size BETWEEN 1 AND 104857600);
ALTER TABLE vc_storage_reservations ADD COLUMN organization_export_id text;
ALTER TABLE vc_storage_reservations ADD CONSTRAINT vc_storage_reservations_export_fk
    FOREIGN KEY (organization_id, organization_export_id)
    REFERENCES vc_organization_exports(organization_id, id) ON DELETE CASCADE;

CREATE OR REPLACE FUNCTION vc_reserve_artifact_storage(
    p_organization_id text,
    p_idempotency_key text,
    p_fingerprint text,
    p_byte_size bigint,
    p_platform_limit bigint,
    p_created_by text
) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    existing vc_storage_reservations%ROWTYPE;
    organization_limit bigint;
    platform_used bigint;
    organization_used bigint;
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context mismatch' USING ERRCODE = '42501';
    END IF;
    IF p_platform_limit <= 0 THEN RETURN 'storage_disabled'; END IF;
    IF p_byte_size < 1 OR p_byte_size > 104857600 THEN
        RAISE EXCEPTION 'artifact size outside supported range' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(742190331);
    SELECT * INTO existing FROM vc_storage_reservations
      WHERE organization_id=p_organization_id AND idempotency_key=p_idempotency_key FOR UPDATE;
    IF FOUND THEN
        IF existing.fingerprint <> p_fingerprint OR existing.byte_size <> p_byte_size THEN RETURN 'key_conflict'; END IF;
        IF existing.status <> 'cancelled' THEN RETURN existing.status; END IF;
    END IF;
    SELECT storage_limit_bytes INTO organization_limit FROM vc_organization_budgets
      WHERE organization_id=p_organization_id;
    IF COALESCE(organization_limit, 0) <= 0 THEN RETURN 'storage_disabled'; END IF;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_organization_exports WHERE expires_at > now()),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE status='reserved'),0)
      INTO platform_used;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts WHERE organization_id=p_organization_id),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_organization_exports WHERE organization_id=p_organization_id AND expires_at > now()),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE organization_id=p_organization_id AND status='reserved'),0)
      INTO organization_used;
    IF platform_used + p_byte_size > p_platform_limit OR organization_used + p_byte_size > organization_limit THEN
        RETURN 'quota_exceeded';
    END IF;
    INSERT INTO vc_storage_reservations
      (organization_id,idempotency_key,fingerprint,byte_size,status,created_by)
    VALUES (p_organization_id,p_idempotency_key,p_fingerprint,p_byte_size,'reserved',p_created_by)
    ON CONFLICT (organization_id,idempotency_key) DO UPDATE SET
      fingerprint=EXCLUDED.fingerprint, byte_size=EXCLUDED.byte_size, status='reserved',
      created_by=EXCLUDED.created_by, created_at=now(), artifact_id=NULL, organization_export_id=NULL;
    RETURN 'reserved';
END;
$$;
REVOKE ALL ON FUNCTION vc_reserve_artifact_storage(text, text, text, bigint, bigint, text) FROM PUBLIC;

COMMIT;
