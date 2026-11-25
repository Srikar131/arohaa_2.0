-- =====================================================================
-- 004_plans_cogs_agents_trunks.sql
--
-- Phase 1 foundation:
-- 1. Dynamic billing plans (removes the hardcoded Rs 6/min prepaid constraint while keeping
--    strict whole-paise integer invariants).
-- 2. Versioned vendor rate cards (arohha_platform only) for paisa-to-paisa COGS tracking.
-- 3. Multi-carrier SIP trunk inventory (Plivo, Exotel vSIP, Vobiz, Tata Tele, Airtel IQ, BYOT).
-- 4. Configurable tenant AI agents and shared per-caller memory (with RLS + DPDP erasure).
--
-- Apply once as arohha_owner, after 003:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 004_plans_cogs_agents_trunks.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

-- ---------------------------------------------------------------------
-- 1. Dynamic Billing Plans (replaces 600-paise prepaid hardcode)
-- ---------------------------------------------------------------------

ALTER TABLE billing_accounts DROP CONSTRAINT IF EXISTS ck_billing_prepaid_rate_is_600;
DROP TRIGGER IF EXISTS trg_call_pulse_cost_guard ON call_sessions;
DROP FUNCTION IF EXISTS arohha_guard_call_pulse_cost();

CREATE TABLE billing_plans (
    plan_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(64) NOT NULL UNIQUE,
    display_name VARCHAR(120) NOT NULL,
    billing_mode VARCHAR(25) NOT NULL
        CHECK (billing_mode IN ('PREPAID_WALLET', 'POSTPAID_ENTERPRISE')),
    monthly_base_fee_paise BIGINT NOT NULL DEFAULT 0 CHECK (monthly_base_fee_paise >= 0),
    rate_per_minute_paise BIGINT NOT NULL
        CHECK (rate_per_minute_paise > 0 AND rate_per_minute_paise % 2 = 0),
    pulse_duration_seconds INTEGER NOT NULL DEFAULT 30
        CHECK (pulse_duration_seconds = 30),
    pulse_cost_paise BIGINT GENERATED ALWAYS AS (rate_per_minute_paise / 2) STORED,
    included_minutes INTEGER NOT NULL DEFAULT 0 CHECK (included_minutes >= 0),
    max_concurrent_calls INTEGER NOT NULL DEFAULT 5 CHECK (max_concurrent_calls > 0),
    max_agents INTEGER NOT NULL DEFAULT 3 CHECK (max_agents > 0),
    features JSONB NOT NULL DEFAULT '{}',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE billing_plans IS 'FR-01, Doc 05. Configurable commercial plans in exact whole paise. Editable by arohha_platform; active catalog readable by arohha_app.';
CREATE TRIGGER trg_billing_plans_updated_at
    BEFORE UPDATE ON billing_plans
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

ALTER TABLE billing_accounts
    ADD COLUMN plan_id UUID REFERENCES billing_plans(plan_id) ON DELETE RESTRICT;

INSERT INTO billing_plans (
    slug, display_name, billing_mode, monthly_base_fee_paise, rate_per_minute_paise,
    included_minutes, max_concurrent_calls, max_agents, features
) VALUES
    ('pilot-payg', 'Pilot Pay-As-You-Go', 'PREPAID_WALLET', 0, 600, 0, 5, 3,
     '{"crm_sync": true, "speed_to_lead": true, "lead_gen_addon": false}'::jsonb),
    ('starter', 'Starter', 'PREPAID_WALLET', 299900, 550, 200, 15, 5,
     '{"crm_sync": true, "speed_to_lead": true, "lead_gen_addon": false}'::jsonb),
    ('growth', 'Growth', 'PREPAID_WALLET', 999900, 450, 1000, 50, 10,
     '{"crm_sync": true, "speed_to_lead": true, "lead_gen_addon": true}'::jsonb),
    ('enterprise', 'Enterprise Postpaid', 'POSTPAID_ENTERPRISE', 4999900, 350, 5000, 300, 50,
     '{"crm_sync": true, "speed_to_lead": true, "lead_gen_addon": true, "byot": true}'::jsonb)
ON CONFLICT (slug) DO NOTHING;

-- ---------------------------------------------------------------------
-- 2. Versioned Vendor Rate Cards (internal COGS truth, arohha_platform only)
-- ---------------------------------------------------------------------

CREATE TABLE vendor_rate_cards (
    rate_card_version VARCHAR(40) PRIMARY KEY,
    effective_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    -- 1 paisa = 10,000 subpaise (SC-009). All keys use integer subpaise.
    telco_rates_subpaise JSONB NOT NULL,
    asr_rates_subpaise_per_sec JSONB NOT NULL,
    llm_rates_subpaise_per_1m JSONB NOT NULL,
    tts_rates_subpaise_per_char JSONB NOT NULL,
    infra_worker_subpaise_per_sec BIGINT NOT NULL CHECK (infra_worker_subpaise_per_sec >= 0),
    livekit_subpaise_per_min BIGINT NOT NULL DEFAULT 0 CHECK (livekit_subpaise_per_min >= 0),
    whatsapp_rates_subpaise JSONB NOT NULL,
    storage_subpaise_per_mb_month BIGINT NOT NULL DEFAULT 0 CHECK (storage_subpaise_per_mb_month >= 0),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE vendor_rate_cards IS 'SC-009, Doc 05. Internal vendor rate cards in integer subpaise (1 paisa = 10,000 subpaise). Strictly arohha_platform only.';
CREATE UNIQUE INDEX uq_vendor_rate_cards_one_active
    ON vendor_rate_cards (is_active) WHERE is_active;

INSERT INTO vendor_rate_cards (
    rate_card_version, is_active, telco_rates_subpaise, asr_rates_subpaise_per_sec,
    llm_rates_subpaise_per_1m, tts_rates_subpaise_per_char,
    infra_worker_subpaise_per_sec, livekit_subpaise_per_min, whatsapp_rates_subpaise,
    storage_subpaise_per_mb_month, notes
) VALUES (
    'v2026-11-gcp-sarvam-plivo',
    TRUE,
    '{
        "PLIVO_INBOUND": 420000,
        "PLIVO_OUTBOUND": 420000,
        "EXOTEL_VSIP_INBOUND": 400000,
        "EXOTEL_VSIP_OUTBOUND": 400000,
        "VOBIZ_OUTBOUND": 450000,
        "TATA_TELE_INBOUND": 250000,
        "TATA_TELE_OUTBOUND": 250000,
        "AIRTEL_IQ_INBOUND": 280000,
        "AIRTEL_IQ_OUTBOUND": 280000,
        "BYOT": 0,
        "WEBRTC": 0
    }'::jsonb,
    '{
        "saaras:v3-realtime": 8333,
        "saaras:v4": 8333
    }'::jsonb,
    '{
        "gemini-3.5-flash": {"input_uncached": 1300000, "input_cached": 325000, "output": 5200000},
        "gemini-3.5-flash-lite": {"input_uncached": 650000, "input_cached": 162500, "output": 2600000},
        "sarvam-m": {"input_uncached": 800000, "input_cached": 800000, "output": 2400000},
        "sarvam-105b": {"input_uncached": 1500000, "input_cached": 1500000, "output": 4500000}
    }'::jsonb,
    '{
        "sarvam": 1500,
        "sarvam_clone": 2000,
        "cartesia": 3500
    }'::jsonb,
    850,
    50000,
    '{
        "UTILITY": 150000,
        "MARKETING": 850000,
        "AUTHENTICATION": 120000
    }'::jsonb,
    200,
    'Baseline GCP asia-south1 + Sarvam + Plivo India rate card (1 paisa = 10,000 subpaise).'
) ON CONFLICT (rate_card_version) DO NOTHING;

-- ---------------------------------------------------------------------
-- 3. Multi-Carrier SIP Trunks (LCR + CPS Pacing + Failover)
-- ---------------------------------------------------------------------

CREATE TABLE sip_trunks (
    trunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(80) NOT NULL UNIQUE,
    provider VARCHAR(30) NOT NULL
        CHECK (provider IN ('PLIVO', 'EXOTEL_VSIP', 'VOBIZ', 'TATA_TELE', 'AIRTEL_IQ', 'BYOT')),
    direction VARCHAR(12) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND', 'BOTH')),
    sip_address VARCHAR(255) NOT NULL,
    livekit_trunk_id VARCHAR(120),
    auth_username VARCHAR(120),
    auth_secret_ref VARCHAR(160),
    allowed_cidrs TEXT[] NOT NULL DEFAULT '{}',
    max_concurrent_channels INTEGER NOT NULL DEFAULT 60 CHECK (max_concurrent_channels > 0),
    max_cps INTEGER NOT NULL DEFAULT 10 CHECK (max_cps > 0),
    cost_per_minute_subpaise BIGINT NOT NULL DEFAULT 420000 CHECK (cost_per_minute_subpaise >= 0),
    priority INTEGER NOT NULL DEFAULT 100,
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    health_status VARCHAR(20) NOT NULL DEFAULT 'HEALTHY'
        CHECK (health_status IN ('HEALTHY', 'DEGRADED', 'DISABLED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE sip_trunks IS 'FR-18, Doc 04. Multi-carrier SIP trunk inventory and least-cost routing configuration. Managed by arohha_platform.';
CREATE INDEX idx_sip_trunks_active ON sip_trunks(is_active, direction, priority, cost_per_minute_subpaise);
CREATE TRIGGER trg_sip_trunks_updated_at
    BEFORE UPDATE ON sip_trunks
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

-- ---------------------------------------------------------------------
-- 4. Configurable AI Agent Teams & Shared Caller Memory
-- ---------------------------------------------------------------------

CREATE TABLE tenant_agents (
    agent_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    name VARCHAR(120) NOT NULL,
    role VARCHAR(30) NOT NULL CHECK (role IN (
        'SPEED_TO_LEAD', 'INBOUND_RECEPTIONIST', 'FOLLOW_UP',
        'APPOINTMENT_REMINDER', 'FEEDBACK_RECOVERY', 'CUSTOM'
    )),
    vertical VARCHAR(40) NOT NULL DEFAULT 'GENERAL' CHECK (vertical IN (
        'REAL_ESTATE', 'CLINICS_HOSPITALS', 'EDTECH_COACHING',
        'AUTOMOTIVE_DEALERSHIPS', 'SALONS_LOCAL_SERVICES', 'B2B_SAAS_AGENCIES', 'GENERAL'
    )),
    persona_name VARCHAR(80) NOT NULL,
    primary_language VARCHAR(10) NOT NULL DEFAULT 'te-IN'
        CHECK (primary_language IN ('te-IN', 'hi-IN', 'en-IN')),
    supported_languages TEXT[] NOT NULL DEFAULT ARRAY['te-IN', 'hi-IN', 'en-IN']::text[],
    voice_config JSONB NOT NULL DEFAULT '{}',
    llm_model VARCHAR(80) NOT NULL DEFAULT 'gemini-3.5-flash',
    system_instructions TEXT NOT NULL DEFAULT '',
    objective_schema JSONB NOT NULL DEFAULT '{}',
    trigger_config JSONB NOT NULL DEFAULT '{}',
    tools_enabled TEXT[] NOT NULL DEFAULT '{}',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_tenant_agents_tenant_id UNIQUE (tenant_id, agent_id)
);
COMMENT ON TABLE tenant_agents IS 'FR-47, Doc 01. Configurable business AI calling team members per tenant with RLS.';
CREATE INDEX idx_tenant_agents_tenant ON tenant_agents(tenant_id, role, is_active);
CREATE TRIGGER trg_tenant_agents_updated_at
    BEFORE UPDATE ON tenant_agents
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

CREATE TABLE customer_memory (
    memory_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    phone_e164 e164_phone,
    preferred_language VARCHAR(10),
    customer_name VARCHAR(120),
    profile_facts JSONB NOT NULL DEFAULT '{}',
    last_summary TEXT,
    last_call_id UUID,
    last_agent_id UUID,
    next_callback_at TIMESTAMPTZ,
    do_not_call BOOLEAN NOT NULL DEFAULT FALSE,
    pii_erased_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_customer_memory_phone UNIQUE (tenant_id, phone_e164),
    CONSTRAINT fk_customer_memory_call
        FOREIGN KEY (tenant_id, last_call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT fk_customer_memory_agent
        FOREIGN KEY (tenant_id, last_agent_id) REFERENCES tenant_agents(tenant_id, agent_id) ON DELETE RESTRICT,
    CONSTRAINT ck_customer_memory_phone_until_erased
        CHECK ((pii_erased_at IS NULL) = (phone_e164 IS NOT NULL)),
    CONSTRAINT ck_customer_memory_erased_state
        CHECK (pii_erased_at IS NULL OR (
            phone_e164 IS NULL AND customer_name IS NULL
            AND last_summary IS NULL AND profile_facts = '{}'::jsonb
        ))
);
COMMENT ON TABLE customer_memory IS 'FR-16, ADR-007. Shared per-caller conversation memory across a tenant AI team, with RLS and DPDP erasure.';
CREATE INDEX idx_customer_memory_callback ON customer_memory(tenant_id, next_callback_at)
    WHERE next_callback_at IS NOT NULL AND NOT do_not_call;
CREATE TRIGGER trg_customer_memory_updated_at
    BEFORE UPDATE ON customer_memory
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

ALTER TABLE call_sessions
    ADD COLUMN agent_id UUID,
    ADD CONSTRAINT fk_call_sessions_agent
        FOREIGN KEY (tenant_id, agent_id) REFERENCES tenant_agents(tenant_id, agent_id) ON DELETE RESTRICT;

ALTER TABLE campaigns
    ADD COLUMN agent_id UUID,
    ADD CONSTRAINT fk_campaigns_agent
        FOREIGN KEY (tenant_id, agent_id) REFERENCES tenant_agents(tenant_id, agent_id) ON DELETE RESTRICT;

-- ---------------------------------------------------------------------
-- 5. RLS & Grants for new tables and columns
-- ---------------------------------------------------------------------

DO $rls$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['tenant_agents', 'customer_memory'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', tbl);
        EXECUTE format(
            $sql$CREATE POLICY tenant_isolation ON %I
                 AS PERMISSIVE FOR ALL TO arohha_app
                 USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                 WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)$sql$,
            tbl
        );
        EXECUTE format(
            $sql$CREATE POLICY platform_all_tenants ON %I
                 AS PERMISSIVE FOR ALL TO arohha_platform
                 USING (true)
                 WITH CHECK (true)$sql$,
            tbl
        );
    END LOOP;
END
$rls$;

ALTER TABLE billing_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE billing_plans FORCE ROW LEVEL SECURITY;
CREATE POLICY active_plans_visible ON billing_plans
    AS PERMISSIVE FOR SELECT TO arohha_app
    USING (NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL AND is_active);
CREATE POLICY platform_all_plans ON billing_plans
    AS PERMISSIVE FOR ALL TO arohha_platform
    USING (true)
    WITH CHECK (true);

GRANT SELECT ON billing_plans TO arohha_app;
GRANT SELECT, INSERT, UPDATE ON billing_plans TO arohha_platform;
GRANT UPDATE (plan_id) ON billing_accounts TO arohha_platform;

-- vendor_rate_cards and sip_trunks: strictly arohha_platform only.
REVOKE ALL ON vendor_rate_cards FROM PUBLIC, arohha_app;
GRANT SELECT, INSERT, UPDATE ON vendor_rate_cards TO arohha_platform;
REVOKE ALL ON sip_trunks FROM PUBLIC, arohha_app;
GRANT SELECT, INSERT, UPDATE ON sip_trunks TO arohha_platform;

-- tenant_agents
GRANT SELECT, INSERT ON tenant_agents TO arohha_app;
GRANT UPDATE (name, role, vertical, persona_name, primary_language, supported_languages,
              voice_config, llm_model, system_instructions, objective_schema,
              trigger_config, tools_enabled, is_active)
    ON tenant_agents TO arohha_app;
GRANT SELECT, INSERT, UPDATE ON tenant_agents TO arohha_platform;

-- customer_memory
GRANT SELECT, INSERT ON customer_memory TO arohha_app;
GRANT UPDATE (preferred_language, customer_name, profile_facts, last_summary,
              last_call_id, last_agent_id, next_callback_at, do_not_call)
    ON customer_memory TO arohha_app;
GRANT SELECT, INSERT ON customer_memory TO arohha_platform;
GRANT UPDATE (phone_e164, preferred_language, customer_name, profile_facts, last_summary,
              last_call_id, last_agent_id, next_callback_at, do_not_call, pii_erased_at)
    ON customer_memory TO arohha_platform;

-- New agent_id references on existing tables
GRANT INSERT (agent_id), UPDATE (agent_id) ON call_sessions TO arohha_app;
GRANT INSERT (agent_id), UPDATE (agent_id) ON campaigns TO arohha_app;
GRANT UPDATE (agent_id) ON campaigns TO arohha_platform;

COMMIT;
