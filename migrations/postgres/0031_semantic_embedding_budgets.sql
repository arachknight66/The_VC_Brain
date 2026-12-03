-- Provider embeddings use the same operator/org caps as evaluation calls.
-- The runtime calls narrow SECURITY DEFINER functions and has no direct table
-- access, so private provider-accounting rows cannot be enumerated by a tenant.
CREATE TABLE IF NOT EXISTS vc_semantic_embedding_reservations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    estimated_usd numeric(20,9) NOT NULL CHECK (estimated_usd > 0),
    settled_usd numeric(20,9),
    actual_usd numeric(20,9),
    input_tokens bigint CHECK (input_tokens >= 0),
    reserved_at timestamptz NOT NULL DEFAULT now(),
    settled_at timestamptz,
    outcome_uncertain boolean NOT NULL DEFAULT false,
    CHECK (settled_usd IS NULL OR settled_usd >= 0),
    CHECK (actual_usd IS NULL OR actual_usd >= 0)
);
ALTER TABLE vc_semantic_embedding_reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_semantic_embedding_reservations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_tenant_policy ON vc_semantic_embedding_reservations;
CREATE POLICY vc_tenant_policy ON vc_semantic_embedding_reservations
    USING (organization_id = current_setting('app.organization_id', true))
    WITH CHECK (organization_id = current_setting('app.organization_id', true));
CREATE INDEX IF NOT EXISTS vc_semantic_embedding_platform_usage_idx
    ON vc_semantic_embedding_reservations (reserved_at);
CREATE INDEX IF NOT EXISTS vc_semantic_embedding_organization_usage_idx
    ON vc_semantic_embedding_reservations (organization_id, reserved_at);
REVOKE ALL PRIVILEGES ON TABLE vc_semantic_embedding_reservations FROM PUBLIC;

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
    platform_row vc_platform_budget%ROWTYPE;
    organization_row vc_organization_budgets%ROWTYPE;
    organization_budget_exists boolean;
    existing_organization_id text;
    existing_estimate numeric(20,9);
    platform_daily numeric(30,9);
    platform_monthly numeric(30,9);
    organization_daily numeric(30,9);
    organization_monthly numeric(30,9);
    utc_day timestamptz := date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    utc_month timestamptz := date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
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
    SELECT * INTO platform_row FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    SELECT * INTO organization_row FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    organization_budget_exists := FOUND;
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
    IF NOT organization_budget_exists OR NOT platform_row.spending_enabled OR
       platform_row.daily_limit_usd <= 0 OR platform_row.monthly_limit_usd <= 0 OR
       NOT organization_row.spending_enabled OR organization_row.daily_limit_usd <= 0 OR
       organization_row.monthly_limit_usd <= 0 THEN
        RETURN false;
    END IF;

    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_platform_usage_reservations WHERE reserved_at >= utc_day), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_semantic_embedding_reservations WHERE reserved_at >= utc_day), 0)
      INTO platform_daily;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_platform_usage_reservations WHERE reserved_at >= utc_month), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_semantic_embedding_reservations WHERE reserved_at >= utc_month), 0)
      INTO platform_monthly;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_usage_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_day), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_semantic_embedding_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_day), 0)
      INTO organization_daily;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_usage_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd))
        FROM vc_semantic_embedding_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0)
      INTO organization_monthly;

    IF platform_daily + p_estimated_usd > platform_row.daily_limit_usd OR
       platform_monthly + p_estimated_usd > platform_row.monthly_limit_usd OR
       organization_daily + p_estimated_usd > organization_row.daily_limit_usd OR
       organization_monthly + p_estimated_usd > organization_row.monthly_limit_usd THEN
        RETURN false;
    END IF;

    INSERT INTO vc_semantic_embedding_reservations (id, organization_id, estimated_usd)
    VALUES (p_reservation_id, p_organization_id, p_estimated_usd);
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION vc_reserve_semantic_embedding_usage(text, text, numeric) FROM PUBLIC;

CREATE OR REPLACE FUNCTION vc_semantic_embedding_reservation_exists(
    p_organization_id text,
    p_reservation_id text
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match semantic reservation lookup' USING ERRCODE = '42501';
    END IF;
    IF p_reservation_id IS NULL OR length(p_reservation_id) NOT BETWEEN 1 AND 128 THEN
        RAISE EXCEPTION 'semantic reservation ID is invalid' USING ERRCODE = '22023';
    END IF;
    RETURN EXISTS (
      SELECT 1 FROM vc_semantic_embedding_reservations AS reservation
      WHERE reservation.organization_id = p_organization_id AND reservation.id = p_reservation_id
    );
END;
$$;
REVOKE ALL ON FUNCTION vc_semantic_embedding_reservation_exists(text, text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION vc_settle_semantic_embedding_usage(
    p_organization_id text,
    p_reservation_id text,
    p_actual_usd numeric,
    p_input_tokens bigint,
    p_uncertain boolean
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    reservation_row vc_semantic_embedding_reservations%ROWTYPE;
    platform_exists boolean;
    organization_exists boolean;
    safe_settlement numeric(20,9);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match semantic budget settlement' USING ERRCODE = '42501';
    END IF;
    IF p_reservation_id IS NULL OR p_uncertain IS NULL OR p_actual_usd < 0 OR p_input_tokens < 0 OR
       (NOT p_uncertain AND (p_actual_usd IS NULL OR p_input_tokens IS NULL)) THEN
        RAISE EXCEPTION 'semantic usage settlement values must be non-negative' USING ERRCODE = '22023';
    END IF;
    PERFORM 1 FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    platform_exists := FOUND;
    PERFORM 1 FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    organization_exists := FOUND;
    IF NOT platform_exists OR NOT organization_exists THEN
        RAISE EXCEPTION 'semantic usage budget is missing' USING ERRCODE = '23503';
    END IF;
    SELECT * INTO reservation_row
      FROM vc_semantic_embedding_reservations
      WHERE id = p_reservation_id AND organization_id = p_organization_id
      FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'semantic usage reservation is missing' USING ERRCODE = '23503';
    END IF;
    -- A retry after uncertain settlement cannot release the amount that was
    -- held against the cap. Operator reconciliation needs a separate audited
    -- action; normal retries use a fresh request ID.
    IF reservation_row.settled_at IS NOT NULL THEN
        RETURN;
    END IF;
    safe_settlement := CASE WHEN p_uncertain
      THEN reservation_row.estimated_usd
      ELSE GREATEST(p_actual_usd, 0)
    END;
    UPDATE vc_semantic_embedding_reservations SET
      settled_usd = safe_settlement,
      actual_usd = CASE WHEN p_uncertain THEN NULL ELSE p_actual_usd END,
      input_tokens = CASE WHEN p_uncertain THEN NULL ELSE p_input_tokens END,
      settled_at = now(), outcome_uncertain = p_uncertain
    WHERE id = p_reservation_id AND organization_id = p_organization_id;
END;
$$;
REVOKE ALL ON FUNCTION vc_settle_semantic_embedding_usage(text, text, numeric, bigint, boolean) FROM PUBLIC;

CREATE OR REPLACE FUNCTION vc_semantic_embedding_usage_summary(p_organization_id text)
RETURNS TABLE(settled_usd numeric, reserved_usd numeric, uncertain_count bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match semantic usage summary' USING ERRCODE = '42501';
    END IF;
    RETURN QUERY
      SELECT
        COALESCE(SUM(reservation.settled_usd) FILTER (WHERE reservation.settled_at IS NOT NULL), 0),
        COALESCE(SUM(reservation.estimated_usd) FILTER (WHERE reservation.settled_at IS NULL), 0),
        COUNT(*) FILTER (WHERE reservation.outcome_uncertain)
      FROM vc_semantic_embedding_reservations AS reservation
      WHERE reservation.organization_id = p_organization_id
        AND reservation.reserved_at >= now() - interval '30 days';
END;
$$;
REVOKE ALL ON FUNCTION vc_semantic_embedding_usage_summary(text) FROM PUBLIC;

-- Extend the existing evaluation reservation gate so it sees semantic calls
-- in both shared platform and organization totals. Its lease checks and write
-- behavior otherwise remain unchanged.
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
    platform_row vc_platform_budget%ROWTYPE;
    organization_row vc_organization_budgets%ROWTYPE;
    platform_daily numeric(30,9);
    platform_monthly numeric(30,9);
    organization_daily numeric(30,9);
    organization_monthly numeric(30,9);
    reservation_id text := md5(random()::text || clock_timestamp()::text);
    utc_day timestamptz := date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    utc_month timestamptz := date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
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

    SELECT * INTO platform_row FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    SELECT * INTO organization_row FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    IF NOT FOUND OR NOT platform_row.spending_enabled OR
       platform_row.daily_limit_usd <= 0 OR platform_row.monthly_limit_usd <= 0 OR
       NOT organization_row.spending_enabled OR organization_row.daily_limit_usd <= 0 OR
       organization_row.monthly_limit_usd <= 0 THEN
        RETURN false;
    END IF;

    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_platform_usage_reservations WHERE reserved_at >= utc_day), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_semantic_embedding_reservations WHERE reserved_at >= utc_day), 0)
      INTO platform_daily;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_platform_usage_reservations WHERE reserved_at >= utc_month), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_semantic_embedding_reservations WHERE reserved_at >= utc_month), 0)
      INTO platform_monthly;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_usage_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_day), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_semantic_embedding_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_day), 0)
      INTO organization_daily;
    SELECT
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_usage_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0) +
      COALESCE((SELECT SUM(COALESCE(settled_usd, estimated_usd)) FROM vc_semantic_embedding_reservations WHERE organization_id = p_organization_id AND reserved_at >= utc_month), 0)
      INTO organization_monthly;

    IF platform_daily + p_estimated_usd > platform_row.daily_limit_usd OR
       platform_monthly + p_estimated_usd > platform_row.monthly_limit_usd OR
       organization_daily + p_estimated_usd > organization_row.daily_limit_usd OR
       organization_monthly + p_estimated_usd > organization_row.monthly_limit_usd THEN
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
REVOKE ALL ON FUNCTION vc_reserve_evaluation_usage(text, text, integer, text, bigint, numeric) FROM PUBLIC;
