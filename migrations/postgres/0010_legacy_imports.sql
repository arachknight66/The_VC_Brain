-- Tenant-scoped source signals and stable source-to-product mappings used by
-- the explicit, operator-approved legacy import workflow.
BEGIN;

CREATE TABLE IF NOT EXISTS vc_signals (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    source text NOT NULL,
    external_id text NOT NULL,
    title text NOT NULL,
    source_url text NOT NULL DEFAULT '',
    query text NOT NULL DEFAULT '',
    score numeric(12,6) NOT NULL DEFAULT 0,
    observed_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'raw',
    summary text NOT NULL DEFAULT '',
    provider_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, source, external_id)
);
CREATE INDEX IF NOT EXISTS vc_signals_org_observed_idx
    ON vc_signals (organization_id, observed_at DESC, id);
CREATE INDEX IF NOT EXISTS vc_signals_org_source_score_idx
    ON vc_signals (organization_id, source, score DESC, observed_at DESC);
ALTER TABLE vc_signals ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_signals FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_signals
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

CREATE TABLE IF NOT EXISTS vc_import_mappings (
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    source_key text NOT NULL,
    source_table text NOT NULL,
    source_id text NOT NULL,
    target_table text NOT NULL,
    target_id text NOT NULL,
    source_fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, source_key, source_table, source_id)
);
ALTER TABLE vc_import_mappings ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_import_mappings FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_import_mappings
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
