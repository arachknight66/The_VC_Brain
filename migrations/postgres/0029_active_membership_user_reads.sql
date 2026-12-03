-- Do not expose user profiles for an organization after membership revocation.
BEGIN;

DROP POLICY IF EXISTS vc_users_tenant_read_policy ON vc_users;
CREATE POLICY vc_users_tenant_read_policy ON vc_users FOR SELECT
    USING (
      id = current_setting('app.user_id', true)
      OR EXISTS (
        SELECT 1 FROM vc_memberships AS membership
        WHERE membership.organization_id = current_setting('app.organization_id', true)
          AND membership.user_id = vc_users.id
          AND membership.revoked_at IS NULL
      )
    );

COMMIT;
