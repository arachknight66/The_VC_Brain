BEGIN;

ALTER TABLE vc_signals ADD COLUMN IF NOT EXISTS reviewed_by text;
ALTER TABLE vc_signals ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;

CREATE TABLE IF NOT EXISTS vc_signal_previews (
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    preview_id text NOT NULL,
    actor_user_id text NOT NULL,
    signals jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, preview_id),
    FOREIGN KEY (organization_id, actor_user_id) REFERENCES vc_memberships(organization_id, user_id) ON DELETE CASCADE
);
ALTER TABLE vc_signal_previews ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_signal_previews FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_signal_previews
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
