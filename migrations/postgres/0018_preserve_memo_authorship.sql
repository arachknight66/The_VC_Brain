BEGIN;

-- A collaborator leaving an organization must not erase immutable decision
-- history. The opaque author_user_id remains as historical attribution.
ALTER TABLE vc_memo_revisions
    DROP CONSTRAINT IF EXISTS vc_memo_revisions_organization_id_author_user_id_fkey;

COMMIT;
