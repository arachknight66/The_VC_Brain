-- Page-level extracted text stays tenant-scoped and separate from evaluation inputs.
BEGIN;

ALTER TABLE vc_artifacts ADD COLUMN original_filename text NOT NULL DEFAULT '';
CREATE UNIQUE INDEX vc_artifacts_org_id_uq ON vc_artifacts (organization_id, id);

CREATE TABLE vc_artifact_pages (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    artifact_id text NOT NULL,
    page_number integer NOT NULL CHECK (page_number BETWEEN 1 AND 50),
    extracted_text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, artifact_id, page_number),
    FOREIGN KEY (organization_id, artifact_id)
        REFERENCES vc_artifacts (organization_id, id) ON DELETE CASCADE
);
CREATE INDEX vc_artifact_pages_lookup_idx
    ON vc_artifact_pages (organization_id, artifact_id, page_number);
ALTER TABLE vc_artifact_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_artifact_pages FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_artifact_pages
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
