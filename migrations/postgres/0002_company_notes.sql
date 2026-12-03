-- Append-only, attributed collaboration notes for company dossiers.
CREATE TABLE IF NOT EXISTS vc_company_notes (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    created_by text NOT NULL REFERENCES vc_users(id),
    idempotency_key text NOT NULL,
    request_fingerprint text NOT NULL,
    body text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 10000),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, idempotency_key),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_company_notes_company_idx
    ON vc_company_notes (organization_id, company_id, created_at DESC, id);

ALTER TABLE vc_company_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_company_notes FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_company_notes;
CREATE POLICY vc_tenant_policy ON vc_company_notes
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
