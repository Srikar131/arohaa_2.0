-- Security & KYC Hardening:
-- 1. Link Google sign-in to verified Google subject (sub) instead of email matching alone.
-- 2. Dedicated erasable tenant_kyc_submissions table so personal legal name / PAN never live in append-only audit_logs.

ALTER TABLE users_rbac ADD COLUMN IF NOT EXISTS google_sub VARCHAR(128);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_rbac_google_sub
    ON users_rbac(google_sub)
    WHERE google_sub IS NOT NULL;

GRANT UPDATE (google_sub) ON users_rbac TO arohha_platform;

CREATE TABLE IF NOT EXISTS tenant_kyc_submissions (
    submission_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    submitted_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    entity_type VARCHAR(20) NOT NULL CHECK (entity_type IN ('INDIVIDUAL', 'BUSINESS')),
    legal_business_name VARCHAR(200),
    tax_id VARCHAR(40),
    dlt_entity_id VARCHAR(64),
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'VERIFIED', 'REJECTED', 'ERASED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT ck_kyc_submissions_erased_state
        CHECK (pii_erased_at IS NULL OR (legal_business_name IS NULL AND tax_id IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_kyc_submissions_tenant_created
    ON tenant_kyc_submissions(tenant_id, created_at DESC);

ALTER TABLE tenant_kyc_submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_kyc_submissions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS kyc_submissions_tenant_isolation ON tenant_kyc_submissions;
CREATE POLICY kyc_submissions_tenant_isolation ON tenant_kyc_submissions
    FOR ALL TO arohha_app
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS kyc_submissions_platform_all ON tenant_kyc_submissions;
CREATE POLICY kyc_submissions_platform_all ON tenant_kyc_submissions
    AS PERMISSIVE FOR ALL TO arohha_platform
    USING (true) WITH CHECK (true);

GRANT SELECT, INSERT ON tenant_kyc_submissions TO arohha_app;
GRANT SELECT, INSERT ON tenant_kyc_submissions TO arohha_platform;
GRANT UPDATE (status, legal_business_name, tax_id, pii_erased_at) ON tenant_kyc_submissions TO arohha_platform;
