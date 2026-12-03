-- Multi-provider auth credentials, one-time email tokens, self-serve organization
-- creation, and dynamic worker candidate discovery.
-- Protected auth tables have FORCE RLS with zero direct grants to the runtime role;
-- all access flows through narrow SECURITY DEFINER functions.
BEGIN;

ALTER TABLE vc_organizations
    ADD COLUMN IF NOT EXISTS fund_type text NOT NULL DEFAULT 'fund'
        CHECK (fund_type IN ('solo', 'fund', 'cvc'));
ALTER TABLE vc_organizations
    ADD COLUMN IF NOT EXISTS thesis_summary text NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS vc_user_credentials (
    user_id text PRIMARY KEY REFERENCES vc_users(id) ON DELETE CASCADE,
    email text NOT NULL UNIQUE,
    password_hash text,
    email_verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS vc_user_credentials_lower_email_uidx
    ON vc_user_credentials (lower(email));

CREATE TABLE IF NOT EXISTS vc_user_oauth_identities (
    id text PRIMARY KEY,
    user_id text NOT NULL REFERENCES vc_users(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('google', 'microsoft')),
    provider_subject text NOT NULL,
    email text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_subject)
);

CREATE TABLE IF NOT EXISTS vc_auth_email_tokens (
    id text PRIMARY KEY,
    email text NOT NULL,
    purpose text NOT NULL CHECK (purpose IN ('magic_link', 'verify_email', 'reset_password')),
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS vc_auth_email_tokens_email_idx
    ON vc_auth_email_tokens (lower(email), created_at DESC);

ALTER TABLE vc_user_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_user_credentials FORCE ROW LEVEL SECURITY;
ALTER TABLE vc_user_oauth_identities ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_user_oauth_identities FORCE ROW LEVEL SECURITY;
ALTER TABLE vc_auth_email_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_auth_email_tokens FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS vc_user_credentials_deny_direct ON vc_user_credentials;
CREATE POLICY vc_user_credentials_deny_direct ON vc_user_credentials
    USING (false) WITH CHECK (false);

DROP POLICY IF EXISTS vc_user_oauth_identities_deny_direct ON vc_user_oauth_identities;
CREATE POLICY vc_user_oauth_identities_deny_direct ON vc_user_oauth_identities
    USING (false) WITH CHECK (false);

DROP POLICY IF EXISTS vc_auth_email_tokens_deny_direct ON vc_auth_email_tokens;
CREATE POLICY vc_auth_email_tokens_deny_direct ON vc_auth_email_tokens
    USING (false) WITH CHECK (false);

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

CREATE OR REPLACE FUNCTION vc_lookup_user_credential(p_email text)
RETURNS TABLE(user_id text, email text, display_name text, password_hash text, email_verified_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_email text := lower(btrim(p_email));
BEGIN
    RETURN QUERY
    SELECT u.id, u.email, u.display_name, c.password_hash, c.email_verified_at
    FROM vc_users AS u
    JOIN vc_user_credentials AS c ON c.user_id = u.id
    WHERE lower(c.email) = v_email
    LIMIT 1;
END;
$$;

CREATE OR REPLACE FUNCTION vc_create_auth_email_token(
    p_id text,
    p_email text,
    p_purpose text,
    p_token_hash text,
    p_expires_at timestamptz
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    INSERT INTO vc_auth_email_tokens (id, email, purpose, token_hash, expires_at)
    VALUES (p_id, lower(btrim(p_email)), p_purpose, p_token_hash, p_expires_at);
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

    INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
    VALUES (
        v_audit_id,
        p_org_id,
        p_user_id,
        'created self-serve organization',
        jsonb_build_object('fund_type', p_fund_type)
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
          AND (n.next_attempt_at IS NULL OR n.next_attempt_at <= now())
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

REVOKE ALL ON FUNCTION vc_upsert_auth_user(text, text, text, boolean) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_lookup_user_credential(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_create_auth_email_token(text, text, text, text, timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_consume_auth_email_token(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_create_self_serve_organization(text, text, text, text, text, text, text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_list_worker_candidate_organizations(integer) FROM PUBLIC;

COMMIT;
