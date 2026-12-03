BEGIN;

CREATE TABLE IF NOT EXISTS vc_decision_scenarios (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
    assumptions jsonb NOT NULL,
    company_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_by text NOT NULL REFERENCES vc_users(id),
    updated_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    CHECK (jsonb_typeof(assumptions) = 'object'),
    CHECK (jsonb_typeof(company_ids) = 'array')
);
CREATE INDEX IF NOT EXISTS vc_decision_scenarios_org_updated_idx
    ON vc_decision_scenarios (organization_id, updated_at DESC, id DESC);

ALTER TABLE vc_decision_scenarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_decision_scenarios FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_decision_scenarios_tenant_policy ON vc_decision_scenarios;
CREATE POLICY vc_decision_scenarios_tenant_policy ON vc_decision_scenarios
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
