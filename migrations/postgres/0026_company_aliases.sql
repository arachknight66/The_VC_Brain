BEGIN;

SET LOCAL search_path = public, extensions, pg_temp;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS vc_company_aliases (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    alias text NOT NULL CHECK (length(trim(alias)) BETWEEN 1 AND 200),
    normalized_alias text NOT NULL CHECK (length(normalized_alias) BETWEEN 1 AND 200),
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, normalized_alias),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS vc_companies_normalized_name_trgm_idx
    ON vc_companies USING gin (normalized_name gin_trgm_ops);

ALTER TABLE vc_company_aliases ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_company_aliases FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_company_aliases_tenant_policy ON vc_company_aliases;
CREATE POLICY vc_company_aliases_tenant_policy ON vc_company_aliases
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
