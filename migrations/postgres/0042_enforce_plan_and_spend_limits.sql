-- Hold every paid call and every plan limit in the database.
--
-- One function now decides whether a paid AI call fits. Evaluations, embeddings,
-- investor chat and AI search all pass through it, so they share the operator's
-- total cap. An organization is held to the lower of the budget its administrator
-- set and the cap of its plan. Seats, monthly evaluations and storage follow the
-- plan too. A NULL seat or evaluation limit means unlimited.
BEGIN;

-- An organization without a subscription row is treated as Free, which is what the
-- subscription page already shows for it.
CREATE OR REPLACE FUNCTION vc_plan_limits(p_organization_id text)
RETURNS TABLE(
    seat_limit integer,
    monthly_ai_cap_usd numeric,
    daily_ai_cap_usd numeric,
    storage_cap_bytes bigint,
    monthly_evaluations_limit integer
)
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
    SELECT s.seat_limit, s.monthly_ai_cap_usd, s.daily_ai_cap_usd,
           s.storage_cap_bytes, s.monthly_evaluations_limit
    FROM vc_organization_subscriptions AS s
    WHERE s.organization_id = p_organization_id
    UNION ALL
    SELECT p.seat_limit, p.monthly_ai_cap_usd, p.daily_ai_cap_usd,
           p.storage_cap_bytes, p.monthly_evaluations_limit
    FROM vc_subscription_plans AS p
    WHERE p.code = 'free' AND NOT EXISTS (
        SELECT 1 FROM vc_organization_subscriptions AS s
        WHERE s.organization_id = p_organization_id
    );
$$;
REVOKE ALL ON FUNCTION vc_plan_limits(text) FROM PUBLIC;

-- Internal: only the reservation functions below call this. It takes the platform
-- row first and the organization row second, and holds both until commit, so
-- concurrent requests cannot both spend the last of a cap.
CREATE OR REPLACE FUNCTION vc_ai_spend_fits(p_organization_id text, p_estimated_usd numeric)
RETURNS boolean
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    platform_row vc_platform_budget%ROWTYPE;
    organization_row vc_organization_budgets%ROWTYPE;
    daily_cap numeric;
    monthly_cap numeric;
    platform_daily numeric;
    platform_monthly numeric;
    organization_daily numeric;
    organization_monthly numeric;
    utc_day timestamptz := date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    utc_month timestamptz := date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
BEGIN
    SELECT * INTO platform_row FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT * INTO organization_row FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    IF NOT FOUND OR NOT platform_row.spending_enabled OR NOT organization_row.spending_enabled THEN
        RETURN false;
    END IF;

    SELECT LEAST(organization_row.daily_limit_usd, plan.daily_ai_cap_usd),
           LEAST(organization_row.monthly_limit_usd, plan.monthly_ai_cap_usd)
      INTO daily_cap, monthly_cap
      FROM vc_plan_limits(p_organization_id) AS plan;
    IF daily_cap IS NULL OR monthly_cap IS NULL OR daily_cap <= 0 OR monthly_cap <= 0 OR
       platform_row.daily_limit_usd <= 0 OR platform_row.monthly_limit_usd <= 0 THEN
        RETURN false;
    END IF;

    -- Unsettled reservations count at their full estimate.
    SELECT COALESCE(SUM(usd) FILTER (WHERE reserved_at >= utc_day), 0), COALESCE(SUM(usd), 0)
      INTO platform_daily, platform_monthly
      FROM (
        SELECT reserved_at, COALESCE(settled_usd, estimated_usd) AS usd
          FROM vc_platform_usage_reservations WHERE reserved_at >= utc_month
        UNION ALL
        SELECT reserved_at, COALESCE(settled_usd, estimated_usd)
          FROM vc_semantic_embedding_reservations WHERE reserved_at >= utc_month
      ) AS spend;
    SELECT COALESCE(SUM(usd) FILTER (WHERE reserved_at >= utc_day), 0), COALESCE(SUM(usd), 0)
      INTO organization_daily, organization_monthly
      FROM (
        SELECT reserved_at, COALESCE(settled_usd, estimated_usd) AS usd
          FROM vc_usage_reservations
          WHERE organization_id = p_organization_id AND reserved_at >= utc_month
        UNION ALL
        SELECT reserved_at, COALESCE(settled_usd, estimated_usd)
          FROM vc_semantic_embedding_reservations
          WHERE organization_id = p_organization_id AND reserved_at >= utc_month
      ) AS spend;

    RETURN platform_daily + p_estimated_usd <= platform_row.daily_limit_usd
       AND platform_monthly + p_estimated_usd <= platform_row.monthly_limit_usd
       AND organization_daily + p_estimated_usd <= daily_cap
       AND organization_monthly + p_estimated_usd <= monthly_cap;
END;
$$;
REVOKE ALL ON FUNCTION vc_ai_spend_fits(text, numeric) FROM PUBLIC;

-- Despite its name this ledger holds every paid call made outside a job:
-- embeddings, investor chat and AI search.
CREATE OR REPLACE FUNCTION vc_reserve_semantic_embedding_usage(
    p_organization_id text,
    p_reservation_id text,
    p_estimated_usd numeric
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    existing_organization_id text;
    existing_estimate numeric(20,9);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match semantic budget reservation' USING ERRCODE = '42501';
    END IF;
    IF p_reservation_id IS NULL OR length(p_reservation_id) NOT BETWEEN 1 AND 128 OR
       p_estimated_usd IS NULL OR p_estimated_usd <= 0 THEN
        RAISE EXCEPTION 'reservation ID and positive estimate are required' USING ERRCODE = '22023';
    END IF;

    -- Keep the same lock order used by evaluation reservations. This makes
    -- concurrent evaluation and embedding calls share one serial budget gate.
    PERFORM 1 FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    PERFORM 1 FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    SELECT organization_id, estimated_usd
      INTO existing_organization_id, existing_estimate
      FROM vc_semantic_embedding_reservations
      WHERE id = p_reservation_id FOR UPDATE;
    IF FOUND THEN
        IF existing_organization_id <> p_organization_id OR existing_estimate <> p_estimated_usd THEN
            RAISE EXCEPTION 'semantic reservation ID was reused with different values' USING ERRCODE = '23505';
        END IF;
        RETURN true;
    END IF;
    IF NOT vc_ai_spend_fits(p_organization_id, p_estimated_usd) THEN
        RETURN false;
    END IF;

    INSERT INTO vc_semantic_embedding_reservations (id, organization_id, estimated_usd)
    VALUES (p_reservation_id, p_organization_id, p_estimated_usd);
    RETURN true;
END;
$$;

CREATE OR REPLACE FUNCTION vc_reserve_evaluation_usage(
    p_organization_id text,
    p_job_id text,
    p_attempt_count integer,
    p_worker_id text,
    p_fencing_token bigint,
    p_estimated_usd numeric
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    reservation_id text := md5(random()::text || clock_timestamp()::text);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match budget reservation' USING ERRCODE = '42501';
    END IF;
    IF p_estimated_usd <= 0 OR p_attempt_count <= 0 THEN
        RAISE EXCEPTION 'positive estimate and attempt are required' USING ERRCODE = '22023';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM vc_jobs
        WHERE organization_id = p_organization_id AND id = p_job_id
          AND status = 'running' AND attempt_count = p_attempt_count
          AND lease_owner = p_worker_id AND fencing_token = p_fencing_token
          AND lease_expires_at > now()
    ) THEN
        RAISE EXCEPTION 'job lease is not current' USING ERRCODE = '40001';
    END IF;
    IF EXISTS (
        SELECT 1 FROM vc_platform_usage_reservations
        WHERE job_id = p_job_id AND attempt_count = p_attempt_count
    ) THEN
        RETURN true;
    END IF;

    IF NOT vc_ai_spend_fits(p_organization_id, p_estimated_usd) THEN
        RETURN false;
    END IF;
    INSERT INTO vc_platform_usage_reservations
      (id, organization_id, job_id, attempt_count, estimated_usd)
    VALUES (reservation_id, p_organization_id, p_job_id, p_attempt_count, p_estimated_usd);
    INSERT INTO vc_usage_reservations
      (id, organization_id, job_id, provider, estimated_usd)
    VALUES (reservation_id, p_organization_id, p_job_id,
            'evaluation_attempt_' || p_attempt_count, p_estimated_usd);
    RETURN true;
END;
$$;

CREATE OR REPLACE FUNCTION vc_reserve_artifact_storage(
    p_organization_id text,
    p_idempotency_key text,
    p_fingerprint text,
    p_byte_size bigint,
    p_platform_limit bigint,
    p_created_by text
) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    existing vc_storage_reservations%ROWTYPE;
    organization_limit bigint;
    platform_used bigint;
    organization_used bigint;
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context mismatch' USING ERRCODE = '42501';
    END IF;
    IF p_platform_limit <= 0 THEN RETURN 'storage_disabled'; END IF;
    IF p_byte_size < 1 OR p_byte_size > 104857600 THEN
        RAISE EXCEPTION 'artifact size outside supported range' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(742190331);
    SELECT * INTO existing FROM vc_storage_reservations
      WHERE organization_id=p_organization_id AND idempotency_key=p_idempotency_key FOR UPDATE;
    IF FOUND THEN
        IF existing.fingerprint <> p_fingerprint OR existing.byte_size <> p_byte_size THEN RETURN 'key_conflict'; END IF;
        IF existing.status <> 'cancelled' THEN RETURN existing.status; END IF;
    END IF;
    SELECT storage_limit_bytes INTO organization_limit FROM vc_organization_budgets
      WHERE organization_id=p_organization_id;
    IF COALESCE(organization_limit, 0) <= 0 THEN RETURN 'storage_disabled'; END IF;
    SELECT LEAST(organization_limit, plan.storage_cap_bytes) INTO organization_limit
      FROM vc_plan_limits(p_organization_id) AS plan;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_organization_exports WHERE expires_at > now()),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE status='reserved'),0)
      INTO platform_used;
    SELECT COALESCE((SELECT sum(byte_size) FROM vc_artifacts WHERE organization_id=p_organization_id),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_organization_exports WHERE organization_id=p_organization_id AND expires_at > now()),0)
         + COALESCE((SELECT sum(byte_size) FROM vc_storage_reservations WHERE organization_id=p_organization_id AND status='reserved'),0)
      INTO organization_used;
    IF platform_used + p_byte_size > p_platform_limit OR organization_used + p_byte_size > organization_limit THEN
        RETURN 'quota_exceeded';
    END IF;
    INSERT INTO vc_storage_reservations
      (organization_id,idempotency_key,fingerprint,byte_size,status,created_by)
    VALUES (p_organization_id,p_idempotency_key,p_fingerprint,p_byte_size,'reserved',p_created_by)
    ON CONFLICT (organization_id,idempotency_key) DO UPDATE SET
      fingerprint=EXCLUDED.fingerprint, byte_size=EXCLUDED.byte_size, status='reserved',
      created_by=EXCLUDED.created_by, created_at=now(), artifact_id=NULL, organization_export_id=NULL;
    RETURN 'reserved';
END;
$$;

-- The month's AI spend from both ledgers, for the subscription page.
CREATE OR REPLACE FUNCTION vc_ai_spend_this_month(p_organization_id text)
RETURNS numeric
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    utc_month timestamptz := date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match AI spend lookup' USING ERRCODE = '42501';
    END IF;
    RETURN COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_usage_reservations
                     WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0)
         + COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_semantic_embedding_reservations
                     WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0);
END;
$$;
REVOKE ALL ON FUNCTION vc_ai_spend_this_month(text) FROM PUBLIC;

-- The two checks below raise instead of returning false, so a caller cannot forget
-- to look at the answer. Each takes a lock that lasts until the caller commits the
-- row it is about to add. SQLSTATE VCE01 = evaluations, VCS01 = seats.
CREATE OR REPLACE FUNCTION vc_require_evaluation_allowance(p_organization_id text)
RETURNS void
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_limit integer;
    v_used integer;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('plan-evaluations:' || p_organization_id, 0));
    SELECT plan.monthly_evaluations_limit INTO v_limit FROM vc_plan_limits(p_organization_id) AS plan;
    IF v_limit IS NULL THEN RETURN; END IF;
    SELECT count(*) INTO v_used FROM vc_evaluations
      WHERE organization_id = p_organization_id
        AND created_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    IF v_used >= v_limit THEN
        RAISE EXCEPTION 'Your plan includes % evaluations a month and all of them are used. The count starts again on the 1st (UTC).', v_limit
          USING ERRCODE = 'VCE01';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION vc_require_evaluation_allowance(text) FROM PUBLIC;

-- Pass p_user_id when somebody joins, or p_invited_email when they are invited.
-- Open invitations count against the limit only when another one is created:
-- somebody who accepts takes the seat their own invitation was holding.
CREATE OR REPLACE FUNCTION vc_require_free_seat(
    p_organization_id text,
    p_user_id text,
    p_invited_email text
) RETURNS void
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_limit integer;
    v_used integer;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('plan-seats:' || p_organization_id, 0));
    SELECT plan.seat_limit INTO v_limit FROM vc_plan_limits(p_organization_id) AS plan;
    IF v_limit IS NULL THEN RETURN; END IF;
    IF p_user_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM vc_memberships
        WHERE organization_id = p_organization_id AND user_id = p_user_id AND revoked_at IS NULL
    ) THEN
        RETURN;
    END IF;
    SELECT count(*) INTO v_used FROM vc_memberships
      WHERE organization_id = p_organization_id AND revoked_at IS NULL;
    IF p_invited_email IS NOT NULL THEN
        v_used := v_used + (
            SELECT count(DISTINCT lower(invited_email)) FROM vc_invitations
            WHERE organization_id = p_organization_id AND accepted_at IS NULL
              AND revoked_at IS NULL AND expires_at > now()
              AND lower(invited_email) <> lower(p_invited_email)
        );
    END IF;
    IF v_used >= v_limit THEN
        RAISE EXCEPTION 'This plan includes % seat(s) and all of them are taken, counting open invitations.', v_limit
          USING ERRCODE = 'VCS01';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION vc_require_free_seat(text, text, text) FROM PUBLIC;

-- Decide whether one more sign-in email may go out. The caller creates the token in
-- the same transaction, so the lock makes the count exact. The answer depends only on
-- how many emails were asked for, never on whether the address has an account.
CREATE INDEX IF NOT EXISTS vc_auth_email_tokens_created_idx ON vc_auth_email_tokens (created_at);

CREATE OR REPLACE FUNCTION vc_auth_email_allowance(
    p_email text,
    p_address_hourly_limit integer,
    p_platform_daily_limit integer
) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('auth-email-allowance', 0));
    IF (SELECT count(*) FROM vc_auth_email_tokens
        WHERE lower(email) = lower(btrim(p_email)) AND created_at > now() - interval '1 hour') >= p_address_hourly_limit THEN
        RETURN 'address_limit';
    END IF;
    -- A UTC calendar day, like the email provider's own daily quota.
    IF (SELECT count(*) FROM vc_auth_email_tokens
        WHERE created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') >= p_platform_daily_limit THEN
        RETURN 'platform_limit';
    END IF;
    RETURN 'allowed';
END;
$$;
REVOKE ALL ON FUNCTION vc_auth_email_allowance(text, integer, integer) FROM PUBLIC;

-- When a stage last saved its snapshot. started_at keeps the first attempt's time, so
-- it cannot say which snapshot is newest after a retry.
ALTER TABLE vc_job_stages ADD COLUMN IF NOT EXISTS checkpointed_at timestamptz;

COMMIT;
