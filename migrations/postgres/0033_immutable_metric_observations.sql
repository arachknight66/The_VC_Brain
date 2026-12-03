-- Metric submissions are immutable; the runtime role may only perform one
-- pending -> accepted/rejected review transition on the review columns.
CREATE OR REPLACE FUNCTION vc_guard_metric_observation_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    threshold_direction text;
    threshold_value numeric(24,8);
    prior_value numeric(24,8);
    prior_date date;
    expected_crossing boolean := false;
    expected_previous numeric(24,8);
BEGIN
    IF OLD.review_status <> 'pending' THEN
        RAISE EXCEPTION 'Metric observation has already been reviewed' USING ERRCODE = '23514';
    END IF;
    IF NEW.review_status NOT IN ('accepted', 'rejected') THEN
        RAISE EXCEPTION 'Metric observation review must be accepted or rejected' USING ERRCODE = '23514';
    END IF;
    IF (to_jsonb(NEW) - ARRAY['review_status', 'reviewed_by', 'reviewed_at', 'review_note',
                              'threshold_crossed', 'previous_value'])
       IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['review_status', 'reviewed_by', 'reviewed_at', 'review_note',
                              'threshold_crossed', 'previous_value']) THEN
        RAISE EXCEPTION 'Submitted metric observation fields are immutable' USING ERRCODE = '23514';
    END IF;

    expected_crossing := false;
    expected_previous := NULL;
    IF NEW.review_status = 'accepted' THEN
        SELECT metric.threshold_direction, metric.threshold_value
          INTO threshold_direction, threshold_value
          FROM vc_tracked_metrics AS metric
         WHERE metric.organization_id = NEW.organization_id AND metric.id = NEW.metric_id
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Tracked metric not found' USING ERRCODE = '23503';
        END IF;
        SELECT value, observed_on INTO prior_value, prior_date
          FROM vc_metric_observations
         WHERE organization_id = NEW.organization_id
           AND metric_id = NEW.metric_id
           AND review_status = 'accepted'
         ORDER BY observed_on DESC, created_at DESC
         LIMIT 1;
        IF FOUND THEN
            IF NEW.observed_on <= prior_date THEN
                RAISE EXCEPTION 'Metric observations must be reviewed in date order' USING ERRCODE = '23514';
            END IF;
            expected_crossing :=
                (threshold_direction = 'above' AND prior_value < threshold_value AND NEW.value >= threshold_value)
                OR (threshold_direction = 'below' AND prior_value > threshold_value AND NEW.value <= threshold_value);
            IF expected_crossing THEN
                expected_previous := prior_value;
            END IF;
        END IF;
    END IF;
    IF NEW.threshold_crossed IS DISTINCT FROM expected_crossing
       OR NEW.previous_value IS DISTINCT FROM expected_previous THEN
        RAISE EXCEPTION 'Metric threshold crossing does not match accepted history' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS vc_metric_observation_immutable_review ON vc_metric_observations;
CREATE TRIGGER vc_metric_observation_immutable_review
BEFORE UPDATE ON vc_metric_observations
FOR EACH ROW EXECUTE FUNCTION vc_guard_metric_observation_update();
