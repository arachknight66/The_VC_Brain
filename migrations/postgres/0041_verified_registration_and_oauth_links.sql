-- Prove control of an email address before a password or an external identity is
-- attached to the account that owns it.
--
-- Registration and first-time Microsoft sign-in now store a pending request on a
-- single-use email token. The pending password or identity is applied only when the
-- emailed link is opened by the browser that started the request (binding_hash).
-- Opening the link anywhere else signs the mailbox owner in and discards the
-- pending request, so nobody can plant a password on someone else's account.
BEGIN;

-- Every password stored so far was accepted without proof of email ownership.
UPDATE vc_user_credentials SET password_hash = NULL, updated_at = now()
WHERE password_hash IS NOT NULL;

-- The unverified write path. Dropping it also closes the hole for an API process
-- that is still running the previous release.
DROP FUNCTION IF EXISTS vc_upsert_auth_user(text, text, text, boolean);

ALTER TABLE vc_auth_email_tokens ADD COLUMN IF NOT EXISTS binding_hash text;
ALTER TABLE vc_auth_email_tokens ADD COLUMN IF NOT EXISTS pending_password_hash text;
ALTER TABLE vc_auth_email_tokens ADD COLUMN IF NOT EXISTS pending_display_name text;
ALTER TABLE vc_auth_email_tokens ADD COLUMN IF NOT EXISTS pending_provider text;
ALTER TABLE vc_auth_email_tokens ADD COLUMN IF NOT EXISTS pending_provider_subject text;

CREATE OR REPLACE FUNCTION vc_create_registration_token(
    p_id text,
    p_email text,
    p_token_hash text,
    p_binding_hash text,
    p_password_hash text,
    p_display_name text,
    p_provider text,
    p_provider_subject text,
    p_expires_at timestamptz
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_email text := lower(btrim(p_email));
BEGIN
    IF v_email = '' OR position('@' IN v_email) = 0 THEN
        RAISE EXCEPTION 'Valid email is required';
    END IF;
    IF COALESCE(p_binding_hash, '') = '' THEN
        RAISE EXCEPTION 'Browser binding is required';
    END IF;
    IF (p_provider IS NULL) <> (p_provider_subject IS NULL) THEN
        RAISE EXCEPTION 'Provider and subject must be supplied together';
    END IF;

    INSERT INTO vc_auth_email_tokens (
        id, email, purpose, token_hash, expires_at, binding_hash,
        pending_password_hash, pending_display_name, pending_provider, pending_provider_subject
    ) VALUES (
        p_id, v_email, 'verify_email', p_token_hash, p_expires_at, p_binding_hash,
        p_password_hash, NULLIF(btrim(p_display_name), ''), p_provider, p_provider_subject
    );
END;
$$;

CREATE OR REPLACE FUNCTION vc_consume_registration_token(
    p_token_hash text,
    p_binding_hash text
) RETURNS TABLE(user_id text, email text, display_name text, registration_applied boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_token vc_auth_email_tokens%ROWTYPE;
    v_user_id text;
    v_applied boolean;
BEGIN
    UPDATE vc_auth_email_tokens AS t
    SET consumed_at = now()
    WHERE t.token_hash = p_token_hash
      AND t.purpose = 'verify_email'
      AND t.consumed_at IS NULL
      AND t.expires_at > now()
    RETURNING t.* INTO v_token;

    IF v_token.id IS NULL THEN
        RETURN;
    END IF;

    v_applied := COALESCE(v_token.binding_hash = p_binding_hash, false);
    v_user_id := 'user:' || v_token.email;

    INSERT INTO vc_users (id, email, display_name, last_seen_at)
    VALUES (
        v_user_id,
        v_token.email,
        COALESCE(CASE WHEN v_applied THEN v_token.pending_display_name END, split_part(v_token.email, '@', 1)),
        now()
    )
    ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

    INSERT INTO vc_user_credentials (user_id, email, password_hash, email_verified_at, updated_at)
    VALUES (
        v_user_id,
        v_token.email,
        CASE WHEN v_applied THEN v_token.pending_password_hash END,
        now(),
        now()
    )
    ON CONFLICT (user_id) DO UPDATE
        SET password_hash = COALESCE(EXCLUDED.password_hash, vc_user_credentials.password_hash),
            email_verified_at = COALESCE(vc_user_credentials.email_verified_at, now()),
            updated_at = now();

    IF v_applied AND v_token.pending_provider IS NOT NULL THEN
        INSERT INTO vc_user_oauth_identities (id, user_id, provider, provider_subject, email)
        VALUES (
            'oauth_' || md5(v_token.pending_provider || ':' || v_token.pending_provider_subject),
            v_user_id,
            v_token.pending_provider,
            v_token.pending_provider_subject,
            v_token.email
        )
        ON CONFLICT (provider, provider_subject) DO NOTHING;
    END IF;

    -- The pending secret has served its purpose; retire it and any sibling request.
    UPDATE vc_auth_email_tokens AS t
    SET pending_password_hash = NULL,
        consumed_at = COALESCE(t.consumed_at, now())
    WHERE t.email = v_token.email AND t.purpose = 'verify_email';

    RETURN QUERY
    SELECT u.id, u.email, u.display_name, v_applied
    FROM vc_users AS u
    WHERE u.id = v_user_id;
END;
$$;

CREATE OR REPLACE FUNCTION vc_lookup_oauth_identity(p_provider text, p_provider_subject text)
RETURNS TABLE(user_id text, email text, display_name text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT u.id, u.email, u.display_name
    FROM vc_user_oauth_identities AS i
    JOIN vc_users AS u ON u.id = i.user_id
    WHERE i.provider = p_provider AND i.provider_subject = p_provider_subject;
$$;

REVOKE ALL ON FUNCTION vc_create_registration_token(text, text, text, text, text, text, text, text, timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_consume_registration_token(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION vc_lookup_oauth_identity(text, text) FROM PUBLIC;

COMMIT;
