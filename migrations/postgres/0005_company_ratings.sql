-- One current, attributed investment rating per active organization member.
CREATE TABLE IF NOT EXISTS vc_company_ratings (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    rater_user_id text NOT NULL REFERENCES vc_users(id),
    score smallint NOT NULL CHECK (score BETWEEN 1 AND 5),
    rationale text NOT NULL DEFAULT '' CHECK (char_length(rationale) <= 3000),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, company_id, rater_user_id),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_company_ratings_company_idx
    ON vc_company_ratings (organization_id, company_id, updated_at DESC);

ALTER TABLE vc_company_ratings ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_company_ratings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_company_ratings;
CREATE POLICY vc_tenant_policy ON vc_company_ratings
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
