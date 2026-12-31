-- The product is a free demo: no paid tier, and one allowance for every workspace.
--
-- The allowance is the 'free' row of vc_subscription_plans. Change that row to change
-- the limits for everybody. The subscription, upgrade-request and billing-event tables
-- stay in place, unread, so no recorded data is lost.
BEGIN;

UPDATE vc_subscription_plans
   SET display_name = 'Demo', tagline = 'The same monthly allowance for every workspace', seat_limit = 5
 WHERE code = 'free';

-- A subscription row no longer changes what a workspace may use.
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
    SELECT p.seat_limit, p.monthly_ai_cap_usd, p.daily_ai_cap_usd,
           p.storage_cap_bytes, p.monthly_evaluations_limit
    FROM vc_subscription_plans AS p
    WHERE p.code = 'free';
$$;

-- The payment webhook was the only caller.
DROP FUNCTION IF EXISTS vc_apply_subscription_billing_event(text, text, text, text, text, text, text, text);

-- The two functions below change only in the wording of their message.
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
        RAISE EXCEPTION 'This workspace has used all % of its evaluations for this month. The count starts again on the 1st (UTC).', v_limit
          USING ERRCODE = 'VCE01';
    END IF;
END;
$$;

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
        RAISE EXCEPTION 'A workspace has % seats and all of them are taken, counting open invitations.', v_limit
          USING ERRCODE = 'VCS01';
    END IF;
END;
$$;

COMMIT;
