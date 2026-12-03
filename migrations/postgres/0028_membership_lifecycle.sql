-- Keep membership history while allowing administrators to revoke access.
BEGIN;

ALTER TABLE vc_memberships ADD COLUMN IF NOT EXISTS revoked_at timestamptz;
CREATE INDEX IF NOT EXISTS vc_memberships_active_org_user_idx
    ON vc_memberships (organization_id, user_id) WHERE revoked_at IS NULL;

-- RLS keeps membership administration inside the selected organization. Fine-
-- grained admin authorization is enforced by the versioned API before writes.
DROP POLICY IF EXISTS vc_memberships_admin_update_policy ON vc_memberships;
CREATE POLICY vc_memberships_admin_update_policy ON vc_memberships FOR UPDATE
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
DROP POLICY IF EXISTS vc_memberships_admin_delete_policy ON vc_memberships;
CREATE POLICY vc_memberships_admin_delete_policy ON vc_memberships FOR DELETE
    USING (organization_id = current_setting('app.organization_id', true));

COMMIT;
