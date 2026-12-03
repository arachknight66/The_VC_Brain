-- Reveal only active teammates in the selected tenant, while retaining
-- self-only reads when resolving every membership during organization select.
DROP POLICY IF EXISTS vc_memberships_tenant_policy ON vc_memberships;
DROP POLICY IF EXISTS vc_memberships_read_policy ON vc_memberships;
DROP POLICY IF EXISTS vc_memberships_insert_self_policy ON vc_memberships;
CREATE POLICY vc_memberships_read_policy ON vc_memberships FOR SELECT
    USING (
      user_id = current_setting('app.user_id', true)
      OR organization_id = current_setting('app.organization_id', true)
    );
CREATE POLICY vc_memberships_insert_self_policy ON vc_memberships FOR INSERT
    WITH CHECK (user_id = current_setting('app.user_id', true));

DROP POLICY IF EXISTS vc_users_self_policy ON vc_users;
DROP POLICY IF EXISTS vc_users_tenant_read_policy ON vc_users;
DROP POLICY IF EXISTS vc_users_self_manage_policy ON vc_users;
CREATE POLICY vc_users_tenant_read_policy ON vc_users FOR SELECT
    USING (
      id = current_setting('app.user_id', true)
      OR EXISTS (
        SELECT 1 FROM vc_memberships AS membership
        WHERE membership.organization_id = current_setting('app.organization_id', true)
          AND membership.user_id = vc_users.id
      )
    );
CREATE POLICY vc_users_self_manage_policy ON vc_users FOR ALL
    USING (id = current_setting('app.user_id', true))
    WITH CHECK (id = current_setting('app.user_id', true));

CREATE TABLE IF NOT EXISTS vc_company_tasks (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    description text NOT NULL DEFAULT '' CHECK (char_length(description) <= 4000),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'blocked', 'done')),
    assigned_to text,
    created_by text NOT NULL REFERENCES vc_users(id),
    updated_by text NOT NULL REFERENCES vc_users(id),
    idempotency_key text NOT NULL,
    request_fingerprint text NOT NULL,
    due_at timestamptz,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, idempotency_key),
    FOREIGN KEY (organization_id, company_id)
        REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, assigned_to)
        REFERENCES vc_memberships(organization_id, user_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS vc_company_tasks_queue_idx
    ON vc_company_tasks (organization_id, status, due_at NULLS LAST, updated_at DESC);
CREATE INDEX IF NOT EXISTS vc_company_tasks_company_idx
    ON vc_company_tasks (organization_id, company_id, updated_at DESC);

ALTER TABLE vc_company_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_company_tasks FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_company_tasks;
CREATE POLICY vc_tenant_policy ON vc_company_tasks
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
