-- Organization-scoped encrypted Slack configuration and retryable delivery leases.
CREATE TABLE IF NOT EXISTS vc_slack_integrations (
    organization_id text PRIMARY KEY REFERENCES vc_organizations(id) ON DELETE CASCADE,
    encrypted_webhook text NOT NULL,
    configured_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_delivery_at timestamptz,
    last_error text
);
ALTER TABLE vc_slack_integrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_slack_integrations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_slack_integrations;
CREATE POLICY vc_tenant_policy ON vc_slack_integrations
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

ALTER TABLE vc_notification_outbox
    ADD COLUMN IF NOT EXISTS event_key text,
    ADD COLUMN IF NOT EXISTS lease_owner text,
    ADD COLUMN IF NOT EXISTS lease_expires_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS vc_notification_outbox_event_key_uidx
    ON vc_notification_outbox (organization_id, event_key)
    WHERE event_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS vc_notification_outbox_claim_idx
    ON vc_notification_outbox (organization_id, status, available_at, created_at);
