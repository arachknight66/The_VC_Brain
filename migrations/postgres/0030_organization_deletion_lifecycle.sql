-- Tombstone organizations immediately, allow seven days for administrator recovery,
-- then remove tenant rows and private objects through the bounded worker.
BEGIN;

ALTER TABLE vc_organizations
    ADD COLUMN IF NOT EXISTS purge_after timestamptz,
    ADD COLUMN IF NOT EXISTS deletion_status text NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS deletion_requested_by text REFERENCES vc_users(id) ON DELETE SET NULL;

ALTER TABLE vc_organizations
    DROP CONSTRAINT IF EXISTS vc_organizations_deletion_status_check;
ALTER TABLE vc_organizations
    ADD CONSTRAINT vc_organizations_deletion_status_check
    CHECK (deletion_status IN ('active', 'pending'));

ALTER TABLE vc_organizations
    DROP CONSTRAINT IF EXISTS vc_organizations_deletion_state_check;
ALTER TABLE vc_organizations
    ADD CONSTRAINT vc_organizations_deletion_state_check CHECK (
      (deletion_status = 'active' AND deleted_at IS NULL AND purge_after IS NULL)
      OR
      (deletion_status = 'pending' AND deleted_at IS NOT NULL AND purge_after IS NOT NULL
       AND purge_after >= deleted_at + interval '7 days')
    );

CREATE INDEX IF NOT EXISTS vc_organizations_pending_purge_idx
    ON vc_organizations (purge_after) WHERE deletion_status = 'pending';

COMMIT;
