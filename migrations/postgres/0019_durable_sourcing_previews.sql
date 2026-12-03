BEGIN;

ALTER TABLE vc_signal_previews
    ADD COLUMN IF NOT EXISTS job_id text,
    ADD COLUMN IF NOT EXISTS errors jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS usage jsonb NOT NULL DEFAULT '{}'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'vc_signal_previews_job_fk'
    ) THEN
        ALTER TABLE vc_signal_previews
            ADD CONSTRAINT vc_signal_previews_job_fk
            FOREIGN KEY (organization_id, job_id)
            REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE;
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS vc_signal_previews_job_idx
    ON vc_signal_previews (organization_id, job_id) WHERE job_id IS NOT NULL;

COMMIT;
