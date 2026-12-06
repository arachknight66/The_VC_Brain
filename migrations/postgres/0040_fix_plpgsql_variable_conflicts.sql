-- Fix PL/pgSQL RETURNS TABLE output-parameter vs table-column ambiguity
-- (#variable_conflict use_column) in auth and self-serve workspace provisioning
-- functions so ON CONFLICT (id) / ON CONFLICT (user_id) resolve cleanly.

BEGIN;

CREATE OR REPLACE FUNCTION vc_upsert_auth_user(
    p_email text,
    p_display_name text,
    p_password_hash text,
    p_email_verified boolean DEFAULT false
) RETURNS TABLE(user_id text, email text, display_name text, email_verified_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_email text := lower(btrim(p_email));
    v_user_id text := 'user:' || lower(btrim(p_email));
    v_name text := COALESCE(NULLIF(btrim(p_display_name), ''), split_part(lower(btrim(p_email)), '@', 1));
BEGIN
    IF v_email = '' OR position('@' IN v_email) = 0 THEN
        RAISE EXCEPTION 'Valid email is required';
    END IF;

    INSERT INTO vc_users (id, email, display_name, last_seen_at)
    VALUES (v_user_id, v_email, v_name, now())
    ON CONFLICT (id) DO UPDATE
        SET display_name = COALESCE(NULLIF(EXCLUDED.display_name, ''), vc_users.display_name),
            last_seen_at = now();

    INSERT INTO vc_user_credentials (user_id, email, password_hash, email_verified_at, updated_at)
    VALUES (
        v_user_id,
        v_email,
        p_password_hash,
        CASE WHEN p_email_verified THEN now() ELSE NULL END,
        now()
    )
    ON CONFLICT (user_id) DO UPDATE
        SET password_hash = COALESCE(EXCLUDED.password_hash, vc_user_credentials.password_hash),
            email_verified_at = COALESCE(vc_user_credentials.email_verified_at, EXCLUDED.email_verified_at),
            updated_at = now();

    RETURN QUERY
    SELECT u.id, u.email, u.display_name, c.email_verified_at
    FROM vc_users AS u
    JOIN vc_user_credentials AS c ON c.user_id = u.id
    WHERE u.id = v_user_id;
END;
$$;

CREATE OR REPLACE FUNCTION vc_consume_auth_email_token(
    p_token_hash text,
    p_purpose text
) RETURNS TABLE(user_id text, email text, display_name text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_email text;
    v_user_id text;
    v_name text;
BEGIN
    UPDATE vc_auth_email_tokens
    SET consumed_at = now()
    WHERE token_hash = p_token_hash
      AND purpose = p_purpose
      AND consumed_at IS NULL
      AND expires_at > now()
    RETURNING vc_auth_email_tokens.email INTO v_email;

    IF v_email IS NULL THEN
        RETURN;
    END IF;

    v_user_id := 'user:' || v_email;
    v_name := split_part(v_email, '@', 1);

    INSERT INTO vc_users (id, email, display_name, last_seen_at)
    VALUES (v_user_id, v_email, v_name, now())
    ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

    INSERT INTO vc_user_credentials (user_id, email, password_hash, email_verified_at, updated_at)
    VALUES (v_user_id, v_email, NULL, now(), now())
    ON CONFLICT (user_id) DO UPDATE
        SET email_verified_at = COALESCE(vc_user_credentials.email_verified_at, now()),
            updated_at = now();

    RETURN QUERY
    SELECT u.id, u.email, u.display_name
    FROM vc_users AS u
    WHERE u.id = v_user_id;
END;
$$;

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
#variable_conflict use_column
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

REVOKE ALL ON FUNCTION vc_upsert_auth_user(text, text, text, boolean) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_consume_auth_email_token(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_create_self_serve_organization(text, text, text, text, text, text, text, integer) FROM PUBLIC;

COMMIT;
