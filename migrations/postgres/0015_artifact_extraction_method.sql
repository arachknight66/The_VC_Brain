BEGIN;

ALTER TABLE vc_artifact_pages
    ADD COLUMN extraction_method text NOT NULL DEFAULT 'selectable_text'
    CHECK (extraction_method IN (
        'selectable_text', 'ocr', 'ocr_unavailable', 'image_unreadable', 'ocr_skipped_limit'
    ));

COMMIT;
