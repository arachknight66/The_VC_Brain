BEGIN;

CREATE TABLE IF NOT EXISTS vc_memo_revisions (
    id text PRIMARY KEY,
    organization_id text NOT NULL,
    evaluation_id text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    content jsonb NOT NULL,
    author_user_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, evaluation_id, version),
    FOREIGN KEY (organization_id, evaluation_id)
        REFERENCES vc_evaluations(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, author_user_id)
        REFERENCES vc_memberships(organization_id, user_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_memo_revisions_evaluation_idx
    ON vc_memo_revisions (organization_id, evaluation_id, version DESC);
ALTER TABLE vc_memo_revisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_memo_revisions FORCE ROW LEVEL SECURITY;
CREATE POLICY vc_tenant_policy ON vc_memo_revisions
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
