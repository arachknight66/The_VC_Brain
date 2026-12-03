-- Phase 6 Commercial GA schema: idempotent Stripe billing webhook ledger,
-- Enterprise SSO configuration, and human-reviewed metric extraction suggestions.
BEGIN;

CREATE TABLE IF NOT EXISTS vc_billing_webhook_events (
    event_id text PRIMARY KEY,
    provider text NOT NULL CHECK (provider IN ('stripe')),
    event_type text NOT NULL,
    organization_id text REFERENCES vc_organizations(id) ON DELETE SET NULL,
    payload_sha256 text NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE vc_billing_webhook_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_billing_webhook_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_billing_webhook_events_deny_direct ON vc_billing_webhook_events;
CREATE POLICY vc_billing_webhook_events_deny_direct ON vc_billing_webhook_events
    USING (false) WITH CHECK (false);

CREATE OR REPLACE FUNCTION vc_apply_subscription_billing_event(
    p_event_id text,
    p_event_type text,
    p_organization_id text,
    p_plan_code text,
    p_status text,
    p_customer_id text,
    p_subscription_id text,
    p_payload_sha256 text
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_inserted integer;
BEGIN
    INSERT INTO vc_billing_webhook_events (
        event_id, provider, event_type, organization_id, payload_sha256
    ) VALUES (
        p_event_id, 'stripe', p_event_type, p_organization_id, p_payload_sha256
    )
    ON CONFLICT (event_id) DO NOTHING;

    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    IF v_inserted = 0 THEN
        RETURN false;
    END IF;

    IF p_organization_id IS NOT NULL AND p_plan_code IS NOT NULL THEN
        INSERT INTO vc_organization_subscriptions (
            organization_id, plan_code, status, seat_limit,
            monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes,
            monthly_evaluations_limit, feature_flags,
            billing_provider, external_customer_id, external_subscription_id, updated_at
        )
        SELECT
            p_organization_id,
            p.code,
            COALESCE(NULLIF(p_status, ''), 'active'),
            p.seat_limit,
            p.monthly_ai_cap_usd,
            p.daily_ai_cap_usd,
            p.storage_cap_bytes,
            p.monthly_evaluations_limit,
            p.feature_flags,
            'stripe',
            p_customer_id,
            p_subscription_id,
            now()
        FROM vc_subscription_plans AS p
        WHERE p.code = p_plan_code
        ON CONFLICT (organization_id) DO UPDATE SET
            plan_code = EXCLUDED.plan_code,
            status = EXCLUDED.status,
            seat_limit = EXCLUDED.seat_limit,
            monthly_ai_cap_usd = EXCLUDED.monthly_ai_cap_usd,
            daily_ai_cap_usd = EXCLUDED.daily_ai_cap_usd,
            storage_cap_bytes = EXCLUDED.storage_cap_bytes,
            monthly_evaluations_limit = EXCLUDED.monthly_evaluations_limit,
            feature_flags = EXCLUDED.feature_flags,
            billing_provider = 'stripe',
            external_customer_id = COALESCE(EXCLUDED.external_customer_id, vc_organization_subscriptions.external_customer_id),
            external_subscription_id = COALESCE(EXCLUDED.external_subscription_id, vc_organization_subscriptions.external_subscription_id),
            updated_at = now();
    END IF;

    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION vc_apply_subscription_billing_event(text, text, text, text, text, text, text, text) FROM PUBLIC;

CREATE TABLE IF NOT EXISTS vc_organization_sso_configs (
    organization_id text PRIMARY KEY REFERENCES vc_organizations(id) ON DELETE CASCADE,
    protocol text NOT NULL CHECK (protocol IN ('oidc', 'saml')),
    issuer_url text NOT NULL,
    client_id text NOT NULL,
    encrypted_secret text,
    email_domains jsonb NOT NULL DEFAULT '[]'::jsonb,
    enabled boolean NOT NULL DEFAULT false,
    updated_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE vc_organization_sso_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_organization_sso_configs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_org_sso_configs_tenant_policy ON vc_organization_sso_configs;
CREATE POLICY vc_org_sso_configs_tenant_policy ON vc_organization_sso_configs
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

CREATE TABLE IF NOT EXISTS vc_metric_extraction_suggestions (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    evidence_id text,
    metric_name text NOT NULL,
    unit text NOT NULL DEFAULT '',
    extracted_value numeric(18,4) NOT NULL,
    observed_period text NOT NULL DEFAULT '',
    supporting_excerpt text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'dismissed')),
    created_by text NOT NULL REFERENCES vc_users(id),
    reviewed_by text REFERENCES vc_users(id),
    reviewed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_metric_suggestions_company_idx
    ON vc_metric_extraction_suggestions (organization_id, company_id, created_at DESC);

ALTER TABLE vc_metric_extraction_suggestions ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_metric_extraction_suggestions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_metric_suggestions_tenant_policy ON vc_metric_extraction_suggestions;
CREATE POLICY vc_metric_suggestions_tenant_policy ON vc_metric_extraction_suggestions
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

COMMIT;
