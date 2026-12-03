-- Immutable, attributed investment committee decisions.
CREATE TABLE IF NOT EXISTS vc_ic_decisions (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    evaluation_id text,
    outcome text NOT NULL CHECK (outcome IN ('invest', 'pass', 'continue_diligence', 'defer')),
    rationale text NOT NULL CHECK (char_length(btrim(rationale)) BETWEEN 1 AND 10000),
    decided_by text NOT NULL REFERENCES vc_users(id),
    idempotency_key text NOT NULL,
    request_fingerprint text NOT NULL,
    decided_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, idempotency_key),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, evaluation_id)
        REFERENCES vc_evaluations(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_ic_decisions_company_idx
    ON vc_ic_decisions (organization_id, company_id, decided_at DESC, id);

ALTER TABLE vc_ic_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_ic_decisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_ic_decisions;
CREATE POLICY vc_tenant_policy ON vc_ic_decisions
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
