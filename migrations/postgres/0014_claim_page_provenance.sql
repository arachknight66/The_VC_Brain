BEGIN;

ALTER TABLE vc_claims
    ADD COLUMN source_artifact_id text,
    ADD COLUMN source_page_number integer,
    ADD CONSTRAINT vc_claims_source_page_pair CHECK (
        (source_artifact_id IS NULL AND source_page_number IS NULL)
        OR (source_artifact_id IS NOT NULL AND source_page_number > 0)
    ),
    ADD CONSTRAINT vc_claims_source_page_fk
        FOREIGN KEY (organization_id, source_artifact_id, source_page_number)
        REFERENCES vc_artifact_pages (organization_id, artifact_id, page_number) ON DELETE CASCADE;

COMMIT;
