-- Reserve private artifact storage atomically before uploading bytes.
BEGIN;

ALTER TABLE vc_organization_budgets
    ADD COLUMN storage_limit_bytes bigint NOT NULL DEFAULT 0
    CHECK (storage_limit_bytes >= 0);

CREATE TABLE vc_storage_reservations (
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size BETWEEN 1 AND 10485760),
    status text NOT NULL CHECK (status IN ('reserved', 'committed', 'cancelled')),
    artifact_id text,
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, idempotency_key),
    FOREIGN KEY (organization_id, artifact_id)
        REFERENCES vc_artifacts (organization_id, id) ON DELETE CASCADE
);
CREATE INDEX vc_storage_reservations_active_idx
    ON vc_storage_reservations (organization_id, status) WHERE status = 'reserved';
ALTER TABLE vc_storage_reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_storage_reservations FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_storage_reservations
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

-- The runtime role cannot aggregate other tenants' rows through forced RLS.
-- This function exposes only a reservation outcome, validates transaction-local
-- tenant context, and owns the global serialization point for quota accounting.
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
    IF p_platform_limit <= 0 THEN
        RETURN 'storage_disabled';
    END IF;
    IF p_byte_size < 1 OR p_byte_size > 10485760 THEN
        RAISE EXCEPTION 'artifact size outside supported range' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(742190331);
    SELECT * INTO existing FROM vc_storage_reservations
      WHERE organization_id=p_organization_id AND idempotency_key=p_idempotency_key FOR UPDATE;
    IF FOUND THEN
        IF existing.fingerprint <> p_fingerprint OR existing.byte_size <> p_byte_size THEN
            RETURN 'key_conflict';
        END IF;
        IF existing.status <> 'cancelled' THEN
            RETURN existing.status;
        END IF;
    END IF;
    SELECT storage_limit_bytes INTO organization_limit FROM vc_organization_budgets
      WHERE organization_id=p_organization_id;
    IF COALESCE(organization_limit, 0) <= 0 THEN
        RETURN 'storage_disabled';
    END IF;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts),0) +
           COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE status='reserved'),0)
      INTO platform_used;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts WHERE organization_id=p_organization_id),0) +
           COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE organization_id=p_organization_id AND status='reserved'),0)
      INTO organization_used;
    IF platform_used + p_byte_size > p_platform_limit OR organization_used + p_byte_size > organization_limit THEN
        RETURN 'quota_exceeded';
    END IF;
    INSERT INTO vc_storage_reservations
      (organization_id,idempotency_key,fingerprint,byte_size,status,created_by)
    VALUES (p_organization_id,p_idempotency_key,p_fingerprint,p_byte_size,'reserved',p_created_by)
    ON CONFLICT (organization_id,idempotency_key) DO UPDATE SET
      fingerprint=EXCLUDED.fingerprint, byte_size=EXCLUDED.byte_size, status='reserved',
      created_by=EXCLUDED.created_by, created_at=now(), artifact_id=NULL;
    RETURN 'reserved';
END;
$$;
REVOKE ALL ON FUNCTION vc_reserve_artifact_storage(text,text,text,bigint,bigint,text) FROM PUBLIC;

COMMIT;
