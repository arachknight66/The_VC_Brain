-- Keep settled spend on a rolling 30-day window, but show open reservations
-- until they are settled regardless of their age. The organization overview
-- separately counts jobs still awaiting an explicit uncertain-provider decision.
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
        COALESCE(SUM(reservation.settled_usd) FILTER (
          WHERE reservation.settled_at IS NOT NULL
            AND reservation.reserved_at >= now() - interval '30 days'
        ), 0),
        COALESCE(SUM(reservation.estimated_usd) FILTER (
          WHERE reservation.settled_at IS NULL
        ), 0),
        COUNT(*) FILTER (
          WHERE reservation.outcome_uncertain
            AND reservation.reserved_at >= now() - interval '30 days'
        )
      FROM vc_semantic_embedding_reservations AS reservation
      WHERE reservation.organization_id = p_organization_id;
END;
$$;
REVOKE ALL ON FUNCTION vc_semantic_embedding_usage_summary(text) FROM PUBLIC;
