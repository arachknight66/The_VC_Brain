-- Durable, tenant-scoped history for scheduled public-source watchlist scans.
CREATE INDEX IF NOT EXISTS vc_watchlists_due_idx
    ON vc_watchlists (organization_id, next_refresh_at, id);

CREATE TABLE IF NOT EXISTS vc_watchlist_observations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    watchlist_id text NOT NULL REFERENCES vc_watchlists(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    job_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('available', 'empty', 'unavailable')),
    results jsonb NOT NULL DEFAULT '[]'::jsonb,
    error_code text,
    observed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, job_id),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, job_id)
        REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_watchlist_observations_history_idx
    ON vc_watchlist_observations (organization_id, watchlist_id, observed_at DESC);

ALTER TABLE vc_watchlist_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_watchlist_observations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_watchlist_observations;
CREATE POLICY vc_tenant_policy ON vc_watchlist_observations
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
