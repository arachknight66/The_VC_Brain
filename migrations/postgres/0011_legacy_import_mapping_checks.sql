-- Restrict the polymorphic import ledger to supported source/target resources.
BEGIN;

ALTER TABLE vc_import_mappings
    ADD CONSTRAINT vc_import_mappings_source_table_check
    CHECK (source_table IN (
        'founders', 'founder_score_history', 'founders_company', 'founders_evaluation',
        'founder_evidence', 'founder_claim', 'signals', 'workspace'
    ));
ALTER TABLE vc_import_mappings
    ADD CONSTRAINT vc_import_mappings_target_table_check
    CHECK (target_table IN (
        'vc_people', 'vc_companies', 'vc_evaluations', 'vc_evidence',
        'vc_claims', 'vc_signals', 'vc_workspace_states'
    ));

COMMIT;
