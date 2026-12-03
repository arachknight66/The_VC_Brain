-- Fix column names in vc_create_self_serve_organization and vc_list_worker_candidate_organizations
-- so fresh installs match vc_organization_budgets (daily_limit_usd, monthly_limit_usd, storage_limit_bytes,
-- spending_enabled) and vc_notification_outbox (available_at).

BEGIN;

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

    INSERT INTO vc_organization_budgets (organization_id, daily_limit_usd, monthly_limit_usd, storage_limit_bytes, spending_enabled)
    VALUES (p_org_id, 0, 0, 26214400, false)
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

CREATE OR REPLACE FUNCTION vc_list_worker_candidate_organizations(p_limit integer DEFAULT 100)
RETURNS TABLE(organization_id text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT DISTINCT candidate.organization_id
    FROM (
        SELECT j.organization_id
        FROM vc_jobs AS j
        WHERE j.status IN ('queued', 'running')
        UNION
        SELECT n.organization_id
        FROM vc_notification_outbox AS n
        WHERE n.status IN ('queued', 'failed')
          AND (n.available_at IS NULL OR n.available_at <= now())
        UNION
        SELECT w.organization_id
        FROM vc_watchlists AS w
        WHERE w.next_refresh_at IS NOT NULL AND w.next_refresh_at <= now()
        UNION
        SELECT o.id AS organization_id
        FROM vc_organizations AS o
        WHERE o.deleted_at IS NOT NULL
    ) AS candidate
    ORDER BY candidate.organization_id
    LIMIT GREATEST(1, LEAST(COALESCE(p_limit, 100), 500));
$$;

REVOKE ALL ON FUNCTION vc_create_self_serve_organization(text, text, text, text, text, text, text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_list_worker_candidate_organizations(integer) FROM PUBLIC;

COMMIT;
