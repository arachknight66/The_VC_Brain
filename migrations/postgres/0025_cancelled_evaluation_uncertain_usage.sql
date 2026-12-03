BEGIN;

CREATE OR REPLACE FUNCTION vc_settle_cancelled_evaluation_uncertain(
    p_organization_id text,
    p_job_id text,
    p_attempt_count integer
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    provider_key text := 'evaluation_attempt_' || p_attempt_count;
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match usage settlement' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM vc_jobs
        WHERE organization_id = p_organization_id AND id = p_job_id
          AND job_type = 'evaluation' AND status = 'awaiting_review'
          AND failure_code = 'provider_outcome_uncertain'
          AND attempt_count = p_attempt_count AND lease_owner IS NULL
          AND lease_expires_at IS NULL
    ) THEN
        RAISE EXCEPTION 'cancelled evaluation is not awaiting provider review' USING ERRCODE = '40001';
    END IF;

    UPDATE vc_usage_reservations
       SET settled_usd = estimated_usd, actual_usd = NULL, settled_at = now(),
           outcome_uncertain = true
     WHERE organization_id = p_organization_id AND job_id = p_job_id
       AND provider = provider_key AND settled_usd IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unsettled evaluation reservation is missing' USING ERRCODE = '23503';
    END IF;

    UPDATE vc_platform_usage_reservations
       SET settled_usd = estimated_usd, actual_usd = NULL, settled_at = now(),
           outcome_uncertain = true
     WHERE organization_id = p_organization_id AND job_id = p_job_id
       AND attempt_count = p_attempt_count AND settled_usd IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unsettled platform reservation is missing' USING ERRCODE = '23503';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION vc_settle_cancelled_evaluation_uncertain(text, text, integer) FROM PUBLIC;

-- Serialize provider settlement against cancellation's job-row update. If the
-- worker settles first, cancellation sees a known settled amount. If
-- cancellation wins first, this guard sees the revoked lease/state and rejects
-- the stale worker before it can write usage.
CREATE OR REPLACE FUNCTION vc_settle_evaluation_usage(
    p_organization_id text,
    p_job_id text,
    p_attempt_count integer,
    p_worker_id text,
    p_fencing_token bigint,
    p_settled_usd numeric,
    p_actual_usd numeric,
    p_uncertain boolean,
    p_prompt_tokens bigint,
    p_completion_tokens bigint,
    p_provider_calls integer,
    p_search_queries integer
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    reservation_amount numeric(12,6);
    provider_key text := 'evaluation_attempt_' || p_attempt_count;
    safe_settlement numeric(12,6);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match budget settlement' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM vc_jobs
     WHERE organization_id = p_organization_id AND id = p_job_id
       AND status = 'running' AND attempt_count = p_attempt_count
       AND lease_owner = p_worker_id AND fencing_token = p_fencing_token
       AND lease_expires_at > now()
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'job lease is not current' USING ERRCODE = '40001';
    END IF;
    SELECT estimated_usd INTO reservation_amount
      FROM vc_usage_reservations
      WHERE organization_id = p_organization_id AND job_id = p_job_id AND provider = provider_key
      FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'provider usage reservation is missing' USING ERRCODE = '23503';
    END IF;
    IF p_settled_usd < 0 OR p_prompt_tokens < 0 OR p_completion_tokens < 0 OR
       p_provider_calls < 0 OR p_search_queries < 0 THEN
        RAISE EXCEPTION 'usage settlement values must be non-negative' USING ERRCODE = '22023';
    END IF;
    safe_settlement := CASE
      WHEN p_uncertain THEN reservation_amount
      ELSE GREATEST(p_settled_usd, COALESCE(p_actual_usd, 0))
    END;
    UPDATE vc_usage_reservations SET
      settled_usd = safe_settlement, actual_usd = p_actual_usd, settled_at = now(),
      outcome_uncertain = p_uncertain, prompt_tokens = p_prompt_tokens,
      completion_tokens = p_completion_tokens, provider_calls = p_provider_calls,
      search_queries = p_search_queries
    WHERE organization_id = p_organization_id AND job_id = p_job_id AND provider = provider_key;
    UPDATE vc_platform_usage_reservations SET
      settled_usd = safe_settlement, actual_usd = p_actual_usd, settled_at = now(),
      outcome_uncertain = p_uncertain
    WHERE organization_id = p_organization_id AND job_id = p_job_id
      AND attempt_count = p_attempt_count;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'platform usage reservation is missing' USING ERRCODE = '23503';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION vc_settle_evaluation_usage(text, text, integer, text, bigint, numeric, numeric, boolean, bigint, bigint, integer, integer) FROM PUBLIC;

COMMIT;
