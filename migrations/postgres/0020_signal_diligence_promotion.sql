-- Link an accepted sourcing observation to the canonical company and
-- evaluation that were explicitly created from it.
CREATE UNIQUE INDEX IF NOT EXISTS vc_evaluations_org_company_id_uidx
    ON vc_evaluations (organization_id, company_id, id);

ALTER TABLE vc_signals
    ADD COLUMN IF NOT EXISTS promoted_company_id text,
    ADD COLUMN IF NOT EXISTS promoted_evaluation_id text,
    ADD COLUMN IF NOT EXISTS promoted_by text,
    ADD COLUMN IF NOT EXISTS promoted_at timestamptz;

ALTER TABLE vc_signals
    ADD CONSTRAINT vc_signals_promotion_pair_check
      CHECK ((promoted_company_id IS NULL) = (promoted_evaluation_id IS NULL));

ALTER TABLE vc_signals
    ADD CONSTRAINT vc_signals_promoted_evaluation_fk
      FOREIGN KEY (organization_id, promoted_company_id, promoted_evaluation_id)
      REFERENCES vc_evaluations (organization_id, company_id, id)
      ON DELETE SET NULL (promoted_company_id, promoted_evaluation_id);

CREATE INDEX IF NOT EXISTS vc_signals_promoted_company_idx
    ON vc_signals (organization_id, promoted_company_id)
    WHERE promoted_company_id IS NOT NULL;
