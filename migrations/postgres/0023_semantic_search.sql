-- Tenant-owned embeddings for explicitly indexed company/evaluation summaries.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS vc_search_embeddings (
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    entity_type text NOT NULL CHECK (entity_type IN ('company', 'evaluation')),
    entity_id text NOT NULL,
    company_id text NOT NULL,
    summary text NOT NULL CHECK (length(summary) BETWEEN 1 AND 12000),
    embedding vector(1536) NOT NULL,
    model text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, entity_type, entity_id),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE,
    CHECK (entity_type <> 'company' OR entity_id = company_id)
);
-- Evaluations are validated against the tenant-owned evaluation table by the indexing API.
CREATE INDEX IF NOT EXISTS vc_search_embeddings_company_idx ON vc_search_embeddings(organization_id, company_id);
CREATE INDEX IF NOT EXISTS vc_search_embeddings_vector_idx ON vc_search_embeddings USING hnsw (embedding vector_cosine_ops);
ALTER TABLE vc_search_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_search_embeddings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_search_embeddings;
CREATE POLICY vc_tenant_policy ON vc_search_embeddings
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
