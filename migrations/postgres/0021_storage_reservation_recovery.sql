-- Retain private object identity before upload so orphaned reservations can be recovered.
BEGIN;

ALTER TABLE vc_storage_reservations
    ADD COLUMN object_key text
    CHECK (object_key IS NULL OR (length(object_key) BETWEEN 1 AND 512 AND position('..' in object_key) = 0));

CREATE INDEX vc_storage_reservations_stale_idx
    ON vc_storage_reservations (created_at)
    WHERE status = 'reserved' AND artifact_id IS NULL;

COMMIT;
