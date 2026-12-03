-- VC Brain product foundation. Apply with a dedicated migration owner; the
-- application connection must use a non-superuser, non-BYPASSRLS role.
BEGIN;

CREATE TABLE IF NOT EXISTS vc_organizations (
    id text PRIMARY KEY,
    name text NOT NULL,
    region text NOT NULL DEFAULT 'eu-central-1',
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);
ALTER TABLE vc_organizations ADD COLUMN IF NOT EXISTS region text NOT NULL DEFAULT 'eu-central-1';
ALTER TABLE vc_organizations ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

CREATE TABLE IF NOT EXISTS vc_users (
    id text PRIMARY KEY,
    email text NOT NULL UNIQUE,
    display_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS vc_memberships (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    user_id text NOT NULL REFERENCES vc_users(id) ON DELETE CASCADE,
    role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member', 'viewer')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS vc_membership_org_user_uidx
    ON vc_memberships (organization_id, user_id);
CREATE INDEX IF NOT EXISTS vc_membership_user_idx ON vc_memberships (user_id, organization_id);

CREATE TABLE IF NOT EXISTS vc_workspace_states (
    organization_id text PRIMARY KEY REFERENCES vc_organizations(id) ON DELETE CASCADE,
    state_json text NOT NULL DEFAULT '{}',
    version integer NOT NULL DEFAULT 0,
    updated_by text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS vc_audit_events (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    actor_user_id text NOT NULL REFERENCES vc_users(id),
    action text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE vc_audit_events ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS vc_invitations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    invited_email text NOT NULL,
    role text NOT NULL CHECK (role IN ('member', 'viewer')),
    token_hash text NOT NULL UNIQUE,
    invited_by text NOT NULL REFERENCES vc_users(id),
    expires_at timestamptz NOT NULL,
    accepted_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS vc_companies (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    name text NOT NULL,
    normalized_name text NOT NULL,
    website_url text,
    sector text,
    stage text,
    geography text,
    profile jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    version integer NOT NULL DEFAULT 1,
    UNIQUE (organization_id, id)
);
CREATE INDEX IF NOT EXISTS vc_companies_name_search_idx
    ON vc_companies USING gin (to_tsvector('simple', name));
CREATE INDEX IF NOT EXISTS vc_companies_org_updated_idx
    ON vc_companies (organization_id, updated_at DESC, id);
CREATE UNIQUE INDEX IF NOT EXISTS vc_companies_org_normalized_name_uidx
    ON vc_companies (organization_id, normalized_name);

CREATE TABLE IF NOT EXISTS vc_people (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    full_name text NOT NULL,
    email text,
    profile jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id)
);

CREATE TABLE IF NOT EXISTS vc_company_people (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL REFERENCES vc_companies(id) ON DELETE CASCADE,
    person_id text NOT NULL REFERENCES vc_people(id) ON DELETE CASCADE,
    relationship text NOT NULL,
    title text,
    start_date date,
    end_date date,
    provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, company_id, person_id, relationship),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, person_id) REFERENCES vc_people(organization_id, id) ON DELETE CASCADE,
    UNIQUE (organization_id, id)
);

CREATE TABLE IF NOT EXISTS vc_evaluations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL REFERENCES vc_companies(id) ON DELETE CASCADE,
    run_number integer NOT NULL,
    status text NOT NULL DEFAULT 'queued',
    input_json jsonb NOT NULL,
    result_json jsonb,
    model_version text,
    prompt_version text,
    score_formula_version text,
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    UNIQUE (organization_id, company_id, run_number),
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_evaluations_company_idx
    ON vc_evaluations (organization_id, company_id, run_number DESC);

CREATE TABLE IF NOT EXISTS vc_evidence (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    evaluation_id text NOT NULL REFERENCES vc_evaluations(id) ON DELETE CASCADE,
    source_category text NOT NULL,
    source_name text NOT NULL,
    source_url text,
    excerpt text NOT NULL,
    observed_at timestamptz NOT NULL DEFAULT now(),
    provenance text NOT NULL CHECK (provenance IN ('founder_assertion', 'retrieved_observation', 'inference', 'human_review')),
    confidence numeric(5,4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    provider_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, evaluation_id) REFERENCES vc_evaluations(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_evidence_evaluation_idx ON vc_evidence (organization_id, evaluation_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS vc_claims (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    evaluation_id text NOT NULL REFERENCES vc_evaluations(id) ON DELETE CASCADE,
    claim_text text NOT NULL,
    source_kind text NOT NULL CHECK (source_kind IN ('founder_assertion', 'retrieved_observation', 'inference', 'human_review')),
    status text NOT NULL CHECK (status IN ('unverified', 'supported', 'contradicted', 'reviewed')),
    confidence numeric(5,4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, id),
    FOREIGN KEY (organization_id, evaluation_id) REFERENCES vc_evaluations(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_claim_evidence (
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    claim_id text NOT NULL REFERENCES vc_claims(id) ON DELETE CASCADE,
    evidence_id text NOT NULL REFERENCES vc_evidence(id) ON DELETE CASCADE,
    supporting_excerpt text NOT NULL,
    PRIMARY KEY (claim_id, evidence_id),
    FOREIGN KEY (organization_id, claim_id) REFERENCES vc_claims(organization_id, id) ON DELETE CASCADE,
    FOREIGN KEY (organization_id, evidence_id) REFERENCES vc_evidence(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_artifacts (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    evaluation_id text NOT NULL REFERENCES vc_evaluations(id) ON DELETE CASCADE,
    artifact_type text NOT NULL,
    object_key text NOT NULL,
    content_type text NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size >= 0),
    sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organization_id, evaluation_id) REFERENCES vc_evaluations(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_jobs (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_type text NOT NULL,
    idempotency_key text,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'awaiting_review', 'succeeded', 'partial', 'failed', 'cancelled')),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    attempt_count integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3,
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_owner text,
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    fencing_token bigint NOT NULL DEFAULT 0,
    current_stage text,
    failure_code text,
    failure_detail text,
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz,
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS vc_jobs_claim_idx ON vc_jobs (organization_id, status, available_at, created_at);
CREATE INDEX IF NOT EXISTS vc_jobs_lease_idx ON vc_jobs (status, lease_expires_at) WHERE status = 'running';

CREATE TABLE IF NOT EXISTS vc_job_stages (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_id text NOT NULL REFERENCES vc_jobs(id) ON DELETE CASCADE,
    stage_key text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'skipped')),
    checkpoint jsonb NOT NULL DEFAULT '{}'::jsonb,
    failure_code text,
    started_at timestamptz,
    completed_at timestamptz,
    duration_ms bigint,
    UNIQUE (job_id, stage_key),
    FOREIGN KEY (organization_id, job_id) REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_job_events (
    cursor bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_id text NOT NULL REFERENCES vc_jobs(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organization_id, job_id) REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS vc_job_events_replay_idx ON vc_job_events (organization_id, job_id, cursor);

CREATE TABLE IF NOT EXISTS vc_usage_reservations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_id text NOT NULL REFERENCES vc_jobs(id) ON DELETE CASCADE,
    provider text NOT NULL,
    estimated_usd numeric(12,6) NOT NULL CHECK (estimated_usd >= 0),
    reserved_at timestamptz NOT NULL DEFAULT now(),
    settled_usd numeric(12,6),
    actual_usd numeric(12,6),
    settled_at timestamptz,
    outcome_uncertain boolean NOT NULL DEFAULT false,
    prompt_tokens bigint NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens bigint NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    provider_calls integer NOT NULL DEFAULT 0 CHECK (provider_calls >= 0),
    search_queries integer NOT NULL DEFAULT 0 CHECK (search_queries >= 0),
    UNIQUE (job_id, provider),
    FOREIGN KEY (organization_id, job_id) REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_organization_budgets (
    organization_id text PRIMARY KEY REFERENCES vc_organizations(id) ON DELETE CASCADE,
    daily_limit_usd numeric(12,4) NOT NULL DEFAULT 0 CHECK (daily_limit_usd >= 0),
    monthly_limit_usd numeric(12,4) NOT NULL DEFAULT 0 CHECK (monthly_limit_usd >= 0),
    spending_enabled boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Platform totals are private operator data. Runtime code may reserve through
-- the narrow SECURITY DEFINER function below, but receives no table grants.
CREATE TABLE IF NOT EXISTS vc_platform_budget (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    daily_limit_usd numeric(12,4) NOT NULL DEFAULT 0 CHECK (daily_limit_usd >= 0),
    monthly_limit_usd numeric(12,4) NOT NULL DEFAULT 0 CHECK (monthly_limit_usd >= 0),
    spending_enabled boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO vc_platform_budget (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS vc_platform_usage_reservations (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    job_id text NOT NULL,
    attempt_count integer NOT NULL CHECK (attempt_count > 0),
    estimated_usd numeric(12,6) NOT NULL CHECK (estimated_usd > 0),
    settled_usd numeric(12,6),
    actual_usd numeric(12,6),
    reserved_at timestamptz NOT NULL DEFAULT now(),
    settled_at timestamptz,
    outcome_uncertain boolean NOT NULL DEFAULT false,
    UNIQUE (job_id, attempt_count),
    FOREIGN KEY (organization_id, job_id) REFERENCES vc_jobs(organization_id, id) ON DELETE CASCADE
);

CREATE OR REPLACE FUNCTION vc_reserve_evaluation_usage(
    p_organization_id text,
    p_job_id text,
    p_attempt_count integer,
    p_worker_id text,
    p_fencing_token bigint,
    p_estimated_usd numeric
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    platform_row vc_platform_budget%ROWTYPE;
    organization_row vc_organization_budgets%ROWTYPE;
    platform_daily numeric(14,6);
    platform_monthly numeric(14,6);
    organization_daily numeric(14,6);
    organization_monthly numeric(14,6);
    reservation_id text := md5(random()::text || clock_timestamp()::text);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match budget reservation' USING ERRCODE = '42501';
    END IF;
    IF p_estimated_usd <= 0 OR p_attempt_count <= 0 THEN
        RAISE EXCEPTION 'positive estimate and attempt are required' USING ERRCODE = '22023';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM vc_jobs
        WHERE organization_id = p_organization_id AND id = p_job_id
          AND status = 'running' AND attempt_count = p_attempt_count
          AND lease_owner = p_worker_id AND fencing_token = p_fencing_token
          AND lease_expires_at > now()
    ) THEN
        RAISE EXCEPTION 'job lease is not current' USING ERRCODE = '40001';
    END IF;
    IF EXISTS (
        SELECT 1 FROM vc_platform_usage_reservations
        WHERE job_id = p_job_id AND attempt_count = p_attempt_count
    ) THEN
        RETURN true;
    END IF;

    SELECT * INTO platform_row FROM vc_platform_budget WHERE id = 1 FOR UPDATE;
    SELECT * INTO organization_row FROM vc_organization_budgets
      WHERE organization_id = p_organization_id FOR UPDATE;
    IF NOT FOUND OR NOT platform_row.spending_enabled OR
       platform_row.daily_limit_usd <= 0 OR platform_row.monthly_limit_usd <= 0 OR
       NOT organization_row.spending_enabled OR organization_row.daily_limit_usd <= 0 OR
       organization_row.monthly_limit_usd <= 0 THEN
        RETURN false;
    END IF;

    SELECT COALESCE(SUM(COALESCE(settled_usd, estimated_usd)), 0) INTO platform_daily
      FROM vc_platform_usage_reservations
      WHERE reserved_at >= (date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC');
    SELECT COALESCE(SUM(COALESCE(settled_usd, estimated_usd)), 0) INTO platform_monthly
      FROM vc_platform_usage_reservations
      WHERE reserved_at >= (date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC');
    SELECT COALESCE(SUM(COALESCE(settled_usd, estimated_usd)), 0) INTO organization_daily
      FROM vc_usage_reservations WHERE organization_id = p_organization_id
       AND reserved_at >= (date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC');
    SELECT COALESCE(SUM(COALESCE(settled_usd, estimated_usd)), 0) INTO organization_monthly
      FROM vc_usage_reservations WHERE organization_id = p_organization_id
       AND reserved_at >= (date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC');

    IF platform_daily + p_estimated_usd > platform_row.daily_limit_usd OR
       platform_monthly + p_estimated_usd > platform_row.monthly_limit_usd OR
       organization_daily + p_estimated_usd > organization_row.daily_limit_usd OR
       organization_monthly + p_estimated_usd > organization_row.monthly_limit_usd THEN
        RETURN false;
    END IF;

    INSERT INTO vc_platform_usage_reservations
      (id, organization_id, job_id, attempt_count, estimated_usd)
    VALUES (reservation_id, p_organization_id, p_job_id, p_attempt_count, p_estimated_usd);
    INSERT INTO vc_usage_reservations
      (id, organization_id, job_id, provider, estimated_usd)
    VALUES (reservation_id, p_organization_id, p_job_id,
            'evaluation_attempt_' || p_attempt_count, p_estimated_usd);
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION vc_reserve_evaluation_usage(text, text, integer, text, bigint, numeric) FROM PUBLIC;

CREATE OR REPLACE FUNCTION vc_settle_evaluation_usage(
    p_organization_id text,
    p_job_id text,
    p_attempt_count integer,
    p_worker_id text,
    p_fencing_token bigint,
    p_settled_usd numeric,
    p_actual_usd numeric,
    p_uncertain boolean,
    p_prompt_tokens bigint,
    p_completion_tokens bigint,
    p_provider_calls integer,
    p_search_queries integer
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    reservation_amount numeric(12,6);
    provider_key text := 'evaluation_attempt_' || p_attempt_count;
    safe_settlement numeric(12,6);
BEGIN
    IF current_setting('app.organization_id', true) IS DISTINCT FROM p_organization_id THEN
        RAISE EXCEPTION 'tenant context does not match budget settlement' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM vc_jobs
        WHERE organization_id = p_organization_id AND id = p_job_id
          AND status = 'running' AND attempt_count = p_attempt_count
          AND lease_owner = p_worker_id AND fencing_token = p_fencing_token
          AND lease_expires_at > now()
    ) THEN
        RAISE EXCEPTION 'job lease is not current' USING ERRCODE = '40001';
    END IF;
    SELECT estimated_usd INTO reservation_amount
      FROM vc_usage_reservations
      WHERE organization_id = p_organization_id AND job_id = p_job_id AND provider = provider_key
      FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'provider usage reservation is missing' USING ERRCODE = '23503';
    END IF;
    IF p_settled_usd < 0 OR p_prompt_tokens < 0 OR p_completion_tokens < 0 OR
       p_provider_calls < 0 OR p_search_queries < 0 THEN
        RAISE EXCEPTION 'usage settlement values must be non-negative' USING ERRCODE = '22023';
    END IF;
    safe_settlement := CASE
      WHEN p_uncertain THEN reservation_amount
      ELSE GREATEST(p_settled_usd, COALESCE(p_actual_usd, 0))
    END;
    UPDATE vc_usage_reservations SET
      settled_usd = safe_settlement, actual_usd = p_actual_usd, settled_at = now(),
      outcome_uncertain = p_uncertain, prompt_tokens = p_prompt_tokens,
      completion_tokens = p_completion_tokens, provider_calls = p_provider_calls,
      search_queries = p_search_queries
    WHERE organization_id = p_organization_id AND job_id = p_job_id AND provider = provider_key;
    UPDATE vc_platform_usage_reservations SET
      settled_usd = safe_settlement, actual_usd = p_actual_usd, settled_at = now(),
      outcome_uncertain = p_uncertain
    WHERE organization_id = p_organization_id AND job_id = p_job_id
      AND attempt_count = p_attempt_count;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'platform usage reservation is missing' USING ERRCODE = '23503';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION vc_settle_evaluation_usage(text, text, integer, text, bigint, numeric, numeric, boolean, bigint, bigint, integer, integer) FROM PUBLIC;

CREATE TABLE IF NOT EXISTS vc_saved_searches (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    name text NOT NULL,
    query text NOT NULL,
    filters jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by text NOT NULL REFERENCES vc_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS vc_watchlists (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    company_id text NOT NULL REFERENCES vc_companies(id) ON DELETE CASCADE,
    added_by text NOT NULL REFERENCES vc_users(id),
    refresh_interval_seconds integer NOT NULL DEFAULT 86400,
    next_refresh_at timestamptz,
    last_success_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, company_id),
    FOREIGN KEY (organization_id, company_id) REFERENCES vc_companies(organization_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vc_notification_outbox (
    id text PRIMARY KEY,
    organization_id text NOT NULL REFERENCES vc_organizations(id) ON DELETE CASCADE,
    provider text NOT NULL,
    event_type text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'delivering', 'delivered', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT now(),
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    delivered_at timestamptz
);

-- Keep organization identity and membership reads possible only within the
-- selected, currently authenticated tenant context.
ALTER TABLE vc_organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_organizations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_organizations_tenant_policy ON vc_organizations;
CREATE POLICY vc_organizations_tenant_policy ON vc_organizations
    USING (id = current_setting('app.organization_id', true));

ALTER TABLE vc_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_users FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_users_self_policy ON vc_users;
CREATE POLICY vc_users_self_policy ON vc_users
    USING (id = current_setting('app.user_id', true));

ALTER TABLE vc_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE vc_memberships FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS vc_memberships_tenant_policy ON vc_memberships;
CREATE POLICY vc_memberships_tenant_policy ON vc_memberships
    USING (user_id = current_setting('app.user_id', true));

DO $$
DECLARE table_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY[
    'vc_workspace_states', 'vc_audit_events', 'vc_invitations', 'vc_companies',
    'vc_people', 'vc_company_people', 'vc_evaluations', 'vc_evidence',
    'vc_claims', 'vc_claim_evidence', 'vc_artifacts', 'vc_jobs', 'vc_job_stages',
    'vc_job_events', 'vc_usage_reservations', 'vc_organization_budgets',
    'vc_saved_searches', 'vc_watchlists', 'vc_notification_outbox'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', table_name);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', table_name);
    EXECUTE format('DROP POLICY IF EXISTS vc_tenant_policy ON %I', table_name);
    EXECUTE format(
      'CREATE POLICY vc_tenant_policy ON %I USING (organization_id = current_setting(''app.organization_id'', true)) WITH CHECK (organization_id = current_setting(''app.organization_id'', true))',
      table_name
    );
  END LOOP;
END $$;

DROP POLICY IF EXISTS vc_tenant_policy ON vc_audit_events;
CREATE POLICY vc_audit_tenant_actor_policy ON vc_audit_events
    USING (
      organization_id = current_setting('app.organization_id', true)
      AND actor_user_id = current_setting('app.user_id', true)
    )
    WITH CHECK (
      organization_id = current_setting('app.organization_id', true)
      AND actor_user_id = current_setting('app.user_id', true)
    );

COMMIT;
