-- Keep investment workflow stage separate from the company's funding round.
ALTER TABLE vc_companies ADD COLUMN IF NOT EXISTS pipeline_stage text;
CREATE INDEX IF NOT EXISTS vc_companies_pipeline_stage_idx
    ON vc_companies (organization_id, pipeline_stage, updated_at DESC);
