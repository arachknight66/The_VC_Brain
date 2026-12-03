-- Align the keyset search index with the API's stable descending cursor order.
CREATE INDEX IF NOT EXISTS vc_companies_org_updated_desc_id_desc_idx
    ON vc_companies (organization_id, updated_at DESC, id DESC);
