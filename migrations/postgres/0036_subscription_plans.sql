-- Tiered PLG subscription catalog, tenant subscription entitlements, and
-- payment-free upgrade request tracking.
BEGIN;

CREATE TABLE IF NOT EXISTS vc_subscription_plans (
    code text PRIMARY KEY CHECK (code IN ('free', 'pro', 'team', 'enterprise')),
    display_name text NOT NULL,
    tagline text NOT NULL,
    monthly_price_usd integer,
    seat_limit integer,
    monthly_ai_cap_usd numeric(12,6) NOT NULL,
    daily_ai_cap_usd numeric(12,6) NOT NULL,
    storage_cap_bytes bigint NOT NULL,
    monthly_evaluations_limit integer,
    feature_flags jsonb NOT NULL DEFAULT '{}'::jsonb,
    sort_order integer NOT NULL DEFAULT 0
);

INSERT INTO vc_subscription_plans (
    code, display_name, tagline, monthly_price_usd, seat_limit,
    monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes,
    monthly_evaluations_limit, feature_flags, sort_order
) VALUES
    (
        'free',
        'Free',
        'For solo angels and scouts exploring evidence-backed diligence',
        0,
        1,
        2.000000,
        1.000000,
        26214400,
        10,
        '{"lexical_search": true, "semantic_search": false, "investor_chat": false, "nl_search": false, "slack_alerts": false, "org_exports": false, "sso_saml": false}'::jsonb,
        1
    ),
    (
        'pro',
        'Pro',
        'For active solo investors running weekly sourcing and deep dives',
        29,
        1,
        25.000000,
        5.000000,
        262144000,
        100,
        '{"lexical_search": true, "semantic_search": true, "investor_chat": true, "nl_search": true, "slack_alerts": false, "org_exports": true, "sso_saml": false}'::jsonb,
        2
    ),
    (
        'team',
        'Team',
        'For seed and boutique funds collaborating across sourcing, diligence, and IC',
        99,
        10,
        150.000000,
        25.000000,
        1073741824,
        500,
        '{"lexical_search": true, "semantic_search": true, "investor_chat": true, "nl_search": true, "slack_alerts": true, "org_exports": true, "sso_saml": false}'::jsonb,
        3
    ),
    (
        'enterprise',
        'Enterprise',
        'For institutional funds and corporate VC arms with custom governance',
        NULL,
        NULL,
        1000.000000,
        150.000000,
        10737418240,
        NULL,
        '{"lexical_search": true, "semantic_search": true, "investor_chat": true, "nl_search": true, "slack_alerts": true, "org_exports": true, "sso_saml": true}'::jsonb,
        4
    )
ON CONFLICT (code) DO UPDATE SET
    display_name = EXCLUDED.display_name,
    tagline = EXCLUDED.tagline,
    monthly_price_usd = EXCLUDED.monthly_price_usd,
    seat_limit = EXCLUDED.seat_limit,
    monthly_ai_cap_usd = EXCLUDED.monthly_ai_cap_usd,
    daily_ai_cap_usd = EXCLUDED.daily_ai_cap_usd,
    storage_cap_bytes = EXCLUDED.storage_cap_bytes,
    monthly_evaluations_limit = EXCLUDED.monthly_evaluations_limit,
    feature_flags = EXCLUDED.feature_flags,
    sort_order = EXCLUDED.sort_order;

CREATE TABLE IF NOT EXISTS vc_organization_subscriptions (
    organization_id text PRIMARY KEY REFERENCES vc_organizations(id) ON DELETE CASCADE,
    plan_code text NOT NULL DEFAULT 'free' REFERENCES vc_subscription_plans(code),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'trialing', 'waitlist_upgrade')),
    seat_limit integer,
    monthly_ai_cap_usd numeric(12,6) NOT NULL DEFAULT 2.000000,
    daily_ai_cap_usd numeric(12,6) NOT NULL DEFAULT 1.000000,
    storage_cap_bytes bigint NOT NULL DEFAULT 26214400,
    monthly_evaluations_limit integer DEFAULT 10,
    feature_flags jsonb NOT NULL DEFAULT '{}'::jsonb,
    billing_provider text,
    external_customer_id text,
    external_subscription_id text,
    updated_by text REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS vc_subscription_upgrade_requests (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    requested_by text NOT NULL REFERENCES vc_users(id),
    current_plan_code text NOT NULL REFERENCES vc_subscription_plans(code),
    requested_plan_code text NOT NULL REFERENCES vc_subscription_plans(code),
    team_size_estimate integer CHECK (team_size_estimate IS NULL OR (team_size_estimate >= 1 AND team_size_estimate <= 500)),
    note text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'reviewed', 'fulfilled', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS vc_subscription_upgrade_requests_org_idx
    ON vc_subscription_upgrade_requests (organization_id, created_at DESC);

ALTER TABLE vc_organization_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_organization_subscriptions FORCE ROW LEVEL SECURITY;
ALTER TABLE vc_subscription_upgrade_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_subscription_upgrade_requests FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS vc_org_subscriptions_tenant_policy ON vc_organization_subscriptions;
CREATE POLICY vc_org_subscriptions_tenant_policy ON vc_organization_subscriptions
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

DROP POLICY IF EXISTS vc_sub_upgrade_requests_tenant_policy ON vc_subscription_upgrade_requests;
CREATE POLICY vc_sub_upgrade_requests_tenant_policy ON vc_subscription_upgrade_requests
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));

-- Backfill existing organizations onto the Free tier cleanly.
INSERT INTO vc_organization_subscriptions (
    organization_id, plan_code, status, seat_limit,
    monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes,
    monthly_evaluations_limit, feature_flags
)
SELECT
    o.id,
    p.code,
    'active',
    p.seat_limit,
    p.monthly_ai_cap_usd,
    p.daily_ai_cap_usd,
    p.storage_cap_bytes,
    p.monthly_evaluations_limit,
    p.feature_flags
FROM vc_organizations AS o
JOIN vc_subscription_plans AS p ON p.code = 'free'
ON CONFLICT (organization_id) DO NOTHING;

-- Keep self-serve organization provisioning synchronized with default Free plan.
CREATE OR REPLACE FUNCTION vc_create_self_serve_organization(
    p_org_id text,
    p_name text,
    p_fund_type text,
    p_thesis_summary text,
    p_user_id text,
    p_email text,
    p_display_name text,
    p_max_orgs integer DEFAULT 5
) RETURNS TABLE(id text, name text, fund_type text, thesis_summary text, deleted_at timestamptz, purge_after timestamptz, deletion_status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_email text := lower(btrim(p_email));
    v_name text := btrim(p_name);
    v_display text := COALESCE(NULLIF(btrim(p_display_name), ''), split_part(v_email, '@', 1));
    v_active_count integer;
    v_membership_id text := 'mem_' || md5(p_org_id || ':' || p_user_id);
    v_audit_id text := 'aud_' || md5(p_org_id || ':create:' || clock_timestamp()::text);
BEGIN
    IF v_name = '' THEN
        RAISE EXCEPTION 'Organization name is required';
    END IF;
    IF p_fund_type NOT IN ('solo', 'fund', 'cvc') THEN
        RAISE EXCEPTION 'Invalid fund_type';
    END IF;

    INSERT INTO vc_users (id, email, display_name, last_seen_at)
    VALUES (p_user_id, v_email, v_display, now())
    ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

    PERFORM pg_advisory_xact_lock(hashtext('self_serve_org:' || p_user_id));

    SELECT COUNT(*) INTO v_active_count
    FROM vc_memberships AS m
    JOIN vc_organizations AS o ON o.id = m.organization_id
    WHERE m.user_id = p_user_id
      AND m.revoked_at IS NULL
      AND o.deleted_at IS NULL;

    IF v_active_count >= GREATEST(1, p_max_orgs) THEN
        RAISE EXCEPTION 'organization_limit_reached';
    END IF;

    INSERT INTO vc_organizations (id, name, fund_type, thesis_summary)
    VALUES (p_org_id, v_name, p_fund_type, COALESCE(p_thesis_summary, ''));

    INSERT INTO vc_memberships (id, organization_id, user_id, role)
    VALUES (v_membership_id, p_org_id, p_user_id, 'admin');

    INSERT INTO vc_organization_budgets (organization_id, daily_cap_usd, monthly_cap_usd, storage_cap_bytes, updated_by)
    VALUES (p_org_id, 0, 0, 0, p_user_id)
    ON CONFLICT (organization_id) DO NOTHING;

    INSERT INTO vc_organization_subscriptions (
        organization_id, plan_code, status, seat_limit,
        monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes,
        monthly_evaluations_limit, feature_flags, updated_by
    )
    SELECT
        p_org_id, p.code, 'active', p.seat_limit,
        p.monthly_ai_cap_usd, p.daily_ai_cap_usd, p.storage_cap_bytes,
        p.monthly_evaluations_limit, p.feature_flags, p_user_id
    FROM vc_subscription_plans AS p
    WHERE p.code = 'free'
    ON CONFLICT (organization_id) DO NOTHING;

    INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
    VALUES (
        v_audit_id,
        p_org_id,
        p_user_id,
        'created self-serve organization',
        jsonb_build_object('fund_type', p_fund_type, 'plan_code', 'free')
    );

    RETURN QUERY
    SELECT o.id, o.name, o.fund_type, o.thesis_summary, o.deleted_at, o.purge_after, o.deletion_status
    FROM vc_organizations AS o
    WHERE o.id = p_org_id;
END;
$$;

COMMIT;
