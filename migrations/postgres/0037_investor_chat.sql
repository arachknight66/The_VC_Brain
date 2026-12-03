-- Tenant-scoped, append-only Investor Chat messages attached to company dossiers.
BEGIN;

CREATE TABLE IF NOT EXISTS vc_company_chat_messages (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    author_user_id text REFERENCES vc_users(id),
    content text NOT NULL,
    reasoning_steps jsonb NOT NULL DEFAULT '[]'::jsonb,
    cited_evidence_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    provider_status text NOT NULL DEFAULT 'available'
        CHECK (provider_status IN ('available', 'unavailable', 'budget_exhausted')),
    idempotency_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS vc_company_chat_messages_company_idx
    ON vc_company_chat_messages (organization_id, company_id, created_at ASC, id ASC);

CREATE UNIQUE INDEX IF NOT EXISTS vc_company_chat_messages_idempotency_uidx
    ON vc_company_chat_messages (organization_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE vc_company_chat_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_company_chat_messages FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS vc_company_chat_messages_tenant_policy ON vc_company_chat_messages;
CREATE POLICY vc_company_chat_messages_tenant_policy ON vc_company_chat_messages
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
