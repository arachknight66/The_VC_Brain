-- Tenant-scoped company metric definitions and append-only evidence-linked observations.
CREATE TABLE IF NOT EXISTS vc_tracked_metrics (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    unit text NOT NULL CHECK (length(unit) BETWEEN 1 AND 32),
    threshold_direction text NOT NULL CHECK (threshold_direction IN ('above', 'below')),
    threshold_value numeric(24,8) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, id, company_id),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX IF NOT EXISTS vc_tracked_metrics_company_name_uidx
    ON vc_tracked_metrics (organization_id, company_id, lower(name), lower(unit));
CREATE INDEX IF NOT EXISTS vc_tracked_metrics_company_idx
    ON vc_tracked_metrics (organization_id, company_id, active, created_at DESC);

CREATE TABLE IF NOT EXISTS vc_metric_observations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    metric_id text NOT NULL,
    company_id text NOT NULL,
    value numeric(24,8) NOT NULL,
    observed_on date NOT NULL,
    evidence_id text NOT NULL,
    supporting_excerpt text NOT NULL CHECK (length(supporting_excerpt) BETWEEN 1 AND 4000),
    submitted_by text NOT NULL REFERENCES vc_users(id),
    review_status text NOT NULL DEFAULT 'pending'
        CHECK (review_status IN ('pending', 'accepted', 'rejected')),
    threshold_crossed boolean NOT NULL DEFAULT false,
    previous_value numeric(24,8),
    reviewed_by text REFERENCES vc_users(id),
    reviewed_at timestamptz,
    review_note text CHECK (review_note IS NULL OR length(review_note) <= 1000),
    idempotency_key text NOT NULL,
    request_fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, idempotency_key),
    FOREIGN KEY (organization_id, metric_id, company_id)
        REFERENCES vc_tracked_metrics(organization_id, id, company_id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, evidence_id)
        REFERENCES vc_evidence(organization_id, id) ON DELETE CASCADE,
    CHECK ((review_status = 'pending' AND reviewed_by IS NULL AND reviewed_at IS NULL)
        OR (review_status IN ('accepted', 'rejected') AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS vc_metric_observations_history_idx
    ON vc_metric_observations (organization_id, metric_id, review_status, observed_on DESC, created_at DESC);

ALTER TABLE vc_tracked_metrics ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_tracked_metrics FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_tracked_metrics;
CREATE POLICY vc_tenant_policy ON vc_tracked_metrics
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

ALTER TABLE vc_metric_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_metric_observations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_metric_observations;
CREATE POLICY vc_tenant_policy ON vc_metric_observations
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
