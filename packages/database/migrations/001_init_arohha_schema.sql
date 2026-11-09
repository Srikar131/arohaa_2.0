-- =============================================================================
-- 001_init_arohha_schema.sql
--
-- The complete Arohha PostgreSQL 16 schema: Doc 10 as corrected by
-- engineering/spec-corrections.md, ADR-005 (billing) and ADR-006 (isolation).
-- Every rule the corrections ask the database to enforce is enforced here.
--
-- Apply once, as arohha_owner, to an empty database, stopping on the first error:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 001_init_arohha_schema.sql
--
-- The three roles are created outside this file (infra/docker/postgres/initdb for
-- the local stack), because creating a role needs a privilege arohha_owner does not
-- have and because passwords must never appear in a migration.
--
-- Terms used in the comments below:
--   tenant-owned: the table has a tenant_id column and row-level security.
--   Erased state: mutable tables holding personal data have pii_erased_at; a CHECK
--     keeps the personal columns NULL once it is set (ADR-007 draft, SC-040).
-- =============================================================================

BEGIN;

DO $preconditions$
DECLARE
    required_role TEXT;
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
    FOREACH required_role IN ARRAY ARRAY['arohha_owner', 'arohha_app', 'arohha_platform'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = required_role) THEN
            RAISE EXCEPTION 'required role % does not exist', required_role;
        END IF;
    END LOOP;
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname IN ('arohha_owner', 'arohha_app', 'arohha_platform')
          AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'the arohha roles must have neither SUPERUSER nor BYPASSRLS (SC-014)';
    END IF;
END
$preconditions$;

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "btree_gist";

-- Phone numbers follow common.v1.json#/$defs/E164.
CREATE DOMAIN e164_phone AS VARCHAR(20)
    CHECK (VALUE ~ '^\+[1-9][0-9]{7,14}$');

-- Lowercase hex of a 32-byte digest: keyed phone hashes (SC-041) and HMAC-SHA256
-- chain signatures (SC-081).
CREATE DOMAIN hex_digest_64 AS CHAR(64)
    CHECK (VALUE ~ '^[0-9a-f]{64}$');

-- =============================================================================
-- Shared trigger functions
-- =============================================================================

-- Raises for every operation it is attached to. Attached as a FOR EACH STATEMENT trigger,
-- so it fires even when row-level security would have left zero rows to affect. It is
-- reserved for tables that are never edited (SC-015) and tenants (SC-020).
CREATE FUNCTION arohha_block_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is forbidden (%)', TG_OP, TG_TABLE_NAME, TG_ARGV[0]
        USING ERRCODE = 'AH001';
END;
$$;
REVOKE ALL ON FUNCTION arohha_block_mutation() FROM PUBLIC;

CREATE FUNCTION arohha_set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_set_updated_at() FROM PUBLIC;

-- =============================================================================
-- 1. Core tenants, users and security (Doc 10 section 2.1)
-- =============================================================================

CREATE TABLE tenants (
    tenant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(80) NOT NULL UNIQUE,
    legal_business_name VARCHAR(200) NOT NULL,
    spoken_brand_name VARCHAR(120) NOT NULL,
    surface_tier VARCHAR(20) NOT NULL DEFAULT 'SURFACE_A_SMB'
        CHECK (surface_tier IN ('SURFACE_A_SMB', 'SURFACE_B_MIDMARKET', 'SURFACE_C_ENTERPRISE')),
    industry_vertical VARCHAR(50) NOT NULL,

    -- UNIQUE is a known launch limit: one owner mobile, one tenant (SC-107). NULL only once erased.
    owner_mobile_e164 e164_phone UNIQUE,
    fallback_human_e164 e164_phone,

    -- NULL until known (SC-019). These columns have no default on purpose.
    carrier_operator VARCHAR(20)
        CHECK (carrier_operator IN ('JIO', 'AIRTEL', 'VI', 'BSNL', 'SIP_BYOT')),
    forwarding_setup_method VARCHAR(30)
        CHECK (forwarding_setup_method IN ('NATIVE_OS_SETTINGS', 'CARRIER_APP', 'DEDICATED_DID', 'LEGACY_USSD', 'SIP_BYOT')),
    forwarding_verified BOOLEAN NOT NULL DEFAULT FALSE,
    forwarding_verified_at TIMESTAMPTZ,

    -- Foreign key and default added after voice_model_registry exists (SC-019).
    active_voice_model_id VARCHAR(64),
    prosody_config JSONB NOT NULL DEFAULT '{
        "speed": 1.04,
        "warmth_pitch": 78,
        "code_switch_ratio": 65,
        "backchannel_enabled": true,
        "breathing_pauses": true
    }',

    dlt_entity_id VARCHAR(64),
    dlt_telemarketer_chain_id VARCHAR(64),
    -- A2P declaration on file for this tenant (SC-203, SC-209). The compliance gate refuses an
    -- outbound AI call without one. NULL means none is on file.
    a2p_declaration_ref VARCHAR(120),
    kyc_status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (kyc_status IN ('PENDING', 'VERIFIED', 'SUSPENDED')),

    -- Tenants are never hard-deleted. Offboarding is this status change (SC-020).
    account_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (account_status IN ('ACTIVE', 'OFFBOARDED')),
    offboarded_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_tenants_contact_present
        CHECK (pii_erased_at IS NOT NULL OR (owner_mobile_e164 IS NOT NULL AND fallback_human_e164 IS NOT NULL)),
    CONSTRAINT ck_tenants_erased_state
        CHECK (pii_erased_at IS NULL OR (owner_mobile_e164 IS NULL AND fallback_human_e164 IS NULL)),
    CONSTRAINT ck_tenants_offboarding
        CHECK ((account_status = 'OFFBOARDED') = (offboarded_at IS NOT NULL))
);
COMMENT ON TABLE tenants IS 'Doc 10 section 2.1. One row per business. Never deleted (SC-020): offboarding is account_status. Visibility: arohha_app can read and update only its own row and cannot add or remove any. arohha_platform can read every row, and it creates tenants and changes their status.';
CREATE TRIGGER trg_tenants_never_deleted
    BEFORE DELETE OR TRUNCATE ON tenants
    FOR EACH STATEMENT EXECUTE FUNCTION arohha_block_mutation('SC-020: tenants are never hard-deleted, offboarding is a status change');
ALTER TABLE tenants ENABLE ALWAYS TRIGGER trg_tenants_never_deleted;
CREATE TRIGGER trg_tenants_updated_at
    BEFORE UPDATE ON tenants
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

CREATE TABLE users_rbac (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- NULL for Arohha staff (SUPERADMIN_* roles), set for every tenant user.
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    email VARCHAR(255) UNIQUE,
    phone_e164 e164_phone UNIQUE,
    full_name VARCHAR(120),
    -- SUPERADMIN_QA is for the people who use page A07 (SC-232).
    role VARCHAR(30) NOT NULL CHECK (role IN (
        'TENANT_OWNER', 'TENANT_OPERATOR', 'TENANT_DEVELOPER',
        'SUPERADMIN_SRE', 'SUPERADMIN_VOICE_RD', 'SUPERADMIN_COMPLIANCE', 'SUPERADMIN_QA'
    )),
    last_login_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_users_staff_have_no_tenant
        CHECK ((role IN ('SUPERADMIN_SRE', 'SUPERADMIN_VOICE_RD', 'SUPERADMIN_COMPLIANCE', 'SUPERADMIN_QA')) = (tenant_id IS NULL)),
    CONSTRAINT ck_users_contact_present
        CHECK (pii_erased_at IS NOT NULL OR (phone_e164 IS NOT NULL AND full_name IS NOT NULL)),
    CONSTRAINT ck_users_erased_state
        CHECK (pii_erased_at IS NULL OR (email IS NULL AND phone_e164 IS NULL AND full_name IS NULL))
);
COMMENT ON TABLE users_rbac IS 'Doc 10 section 2.1. Tenant users and Arohha staff. Rows with tenant_id NULL are staff: only arohha_platform can read them, arohha_app never can. Global UNIQUE on email and phone is a known launch limit (SC-107).';
CREATE INDEX idx_users_tenant ON users_rbac(tenant_id);

-- =============================================================================
-- 2. Voice model registry, phoneme lexicon and fine-tuning studio (Doc 10 section 2.2)
-- =============================================================================

CREATE TABLE voice_model_registry (
    model_id VARCHAR(64) PRIMARY KEY,
    display_name VARCHAR(150) NOT NULL,
    base_provider VARCHAR(50) NOT NULL,
    model_training_mode VARCHAR(35) NOT NULL DEFAULT 'LEXICON_AND_PROSODY_ADAPTER'
        CHECK (model_training_mode IN ('LEXICON_AND_PROSODY_ADAPTER', 'OPEN_WEIGHT_LORA')),
    lora_checkpoint_s3_uri TEXT,
    supported_languages TEXT[] NOT NULL,

    -- Quality metrics are NULL until measured, with no default (SC-017). The release gate
    -- treats NULL as failing, which the CHECK below enforces beyond the lab stage.
    mos_overall NUMERIC(3, 2) CHECK (mos_overall BETWEEN 1 AND 5),
    mos_code_switch NUMERIC(3, 2) CHECK (mos_code_switch BETWEEN 1 AND 5),
    mos_8khz_cellular NUMERIC(3, 2) CHECK (mos_8khz_cellular BETWEEN 1 AND 5),
    p50_ttfb_ms INTEGER CHECK (p50_ttfb_ms >= 0),
    caller_repeat_ask_rate_pct NUMERIC(4, 2) CHECK (caller_repeat_ask_rate_pct BETWEEN 0 AND 100),
    caller_hangup_under_5s_pct NUMERIC(4, 2) CHECK (caller_hangup_under_5s_pct BETWEEN 0 AND 100),

    release_stage VARCHAR(30) NOT NULL DEFAULT 'INTERNAL_LAB'
        CHECK (release_stage IN ('INTERNAL_LAB', 'SHADOW_EVAL_5', 'CANARY_15', 'PRODUCTION_GA', 'DEPRECATED')),
    sample_utterance TEXT NOT NULL,
    promoted_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    promoted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- FR-05: LoRA training targets open-weight models only, so a closed API model cannot be
    -- recorded as a LoRA checkpoint.
    CONSTRAINT ck_voice_lora_open_weight_only
        CHECK (model_training_mode <> 'OPEN_WEIGHT_LORA'
               OR base_provider NOT IN ('SARVAM_BULBUL_API', 'CARTESIA_API')),
    -- SC-017: past the lab, a model must have measured quality on record.
    CONSTRAINT ck_voice_promotion_needs_measurements
        CHECK (release_stage IN ('INTERNAL_LAB', 'DEPRECATED')
               OR (mos_overall IS NOT NULL AND mos_code_switch IS NOT NULL
                   AND mos_8khz_cellular IS NOT NULL AND p50_ttfb_ms IS NOT NULL)),
    CONSTRAINT ck_voice_ga_needs_caller_metrics
        CHECK (release_stage <> 'PRODUCTION_GA'
               OR (caller_repeat_ask_rate_pct IS NOT NULL AND caller_hangup_under_5s_pct IS NOT NULL))
);
COMMENT ON TABLE voice_model_registry IS 'Doc 10 section 2.2, Doc 11 section 4. Global table, no tenant_id. Visibility: a tenant session sees only customer-visible stages (CANARY_15, PRODUCTION_GA). INTERNAL_LAB, SHADOW_EVAL_5 and DEPRECATED rows are visible only to arohha_platform, which also writes the registry. arohha_app with no tenant set sees no rows.';

-- SC-019: a new tenant takes the release gate's current PRODUCTION_GA model. If no model
-- has reached PRODUCTION_GA the default is NULL, and that tenant cannot go live until it
-- picks one; the worker refuses to start a call without a voice model.
CREATE FUNCTION arohha_current_ga_voice_model() RETURNS VARCHAR
LANGUAGE sql STABLE AS $$
    SELECT model_id
    FROM voice_model_registry
    WHERE release_stage = 'PRODUCTION_GA'
    ORDER BY promoted_at DESC NULLS LAST, model_id
    LIMIT 1
$$;
REVOKE ALL ON FUNCTION arohha_current_ga_voice_model() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION arohha_current_ga_voice_model() TO arohha_platform;

ALTER TABLE tenants
    ALTER COLUMN active_voice_model_id SET DEFAULT arohha_current_ga_voice_model(),
    ADD CONSTRAINT fk_tenants_active_voice_model
        FOREIGN KEY (active_voice_model_id) REFERENCES voice_model_registry(model_id) ON DELETE RESTRICT;

CREATE TABLE tenant_phoneme_lexicons (
    lexicon_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    raw_word_or_phrase VARCHAR(120) NOT NULL,
    language_code VARCHAR(20) NOT NULL DEFAULT 'te-IN',
    ipa_or_phonetic_override VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE tenant_phoneme_lexicons IS 'Doc 10 section 2.2, Doc 11 section 2 stage 2. Native-script pronunciation overrides per tenant (SC-143).';
CREATE INDEX idx_phoneme_tenant ON tenant_phoneme_lexicons(tenant_id, is_active);

-- =============================================================================
-- 3. Fact-Graph and "Needs You" (Doc 10 section 2.3)
-- =============================================================================

CREATE TABLE tenant_fact_graphs (
    fact_graph_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    status VARCHAR(25) NOT NULL CHECK (status IN ('DRAFT', 'PREFLIGHT_VERIFIED', 'ACTIVE', 'ARCHIVED')),

    canonical_json JSONB NOT NULL,
    -- NULL for a draft that has never been compiled.
    compiled_prompt_prefix TEXT,
    gemini_cache_name VARCHAR(255),
    cache_expires_at TIMESTAMPTZ,
    -- NULL until compiled. SC-134 removes WARM_PINNED, which no hosted API offers.
    llm_cache_status VARCHAR(20)
        CHECK (llm_cache_status IN ('IMPLICIT_ONLY', 'EXPLICIT_ACTIVE', 'EXPLICIT_EXPIRED', 'CACHE_INELIGIBLE')),

    -- compiled-maps.v2.json: what the verifier reads at call start.
    entity_price_map JSONB NOT NULL DEFAULT '{}',
    policy_claim_map JSONB NOT NULL DEFAULT '{}',
    hours_map JSONB NOT NULL DEFAULT '{}',
    fact_map JSONB NOT NULL DEFAULT '{}',
    item_lexicon JSONB NOT NULL DEFAULT '{}',

    strict_bargaining_policy VARCHAR(30) NOT NULL DEFAULT 'ZERO_DISCOUNT'
        CHECK (strict_bargaining_policy IN ('ZERO_DISCOUNT', 'ALLOW_UP_TO_X_PCT')),
    max_discount_pct INTEGER NOT NULL DEFAULT 0 CHECK (max_discount_pct BETWEEN 0 AND 100),

    created_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (tenant_id, version_number),
    CONSTRAINT uq_fact_graphs_tenant_id UNIQUE (tenant_id, fact_graph_id),
    CONSTRAINT ck_fact_graphs_compiled_unless_draft
        CHECK (status = 'DRAFT' OR compiled_prompt_prefix IS NOT NULL),
    CONSTRAINT ck_fact_graphs_zero_discount
        CHECK (strict_bargaining_policy <> 'ZERO_DISCOUNT' OR max_discount_pct = 0)
);
COMMENT ON TABLE tenant_fact_graphs IS 'Doc 10 section 2.3, Doc 03 sections 2 and 3, SC-062, SC-134, SC-220. One version per row. At most one ACTIVE version per tenant.';
CREATE UNIQUE INDEX uq_fact_graphs_one_active ON tenant_fact_graphs(tenant_id) WHERE status = 'ACTIVE';

CREATE TABLE telecom_number_inventory (
    number_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    e164_number e164_phone NOT NULL UNIQUE,
    number_type VARCHAR(30) NOT NULL CHECK (number_type IN (
        'SHARED_INGRESS_DID', 'DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN',
        'TRAI_1600_TRANSACTIONAL', 'TRAI_1601_TRANSACTIONAL', 'TRAI_140_PROMOTIONAL',
        'A2P_DECLARED_NUMBER'
    )),
    telecom_circle VARCHAR(30) NOT NULL,
    provider VARCHAR(30) NOT NULL,
    sip_trunk_uri VARCHAR(255) NOT NULL,
    max_concurrent_channels INTEGER NOT NULL DEFAULT 60 CHECK (max_concurrent_channels > 0),
    monthly_rental_cost_paise BIGINT NOT NULL DEFAULT 0 CHECK (monthly_rental_cost_paise >= 0),
    assigned_tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE', 'QUARANTINED', 'RETIRED')),
    -- A declared ordinary number carries its own declaration reference (SC-209).
    a2p_declaration_ref VARCHAR(120),
    quarantine_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_numbers_declared_number_has_reference
        CHECK (number_type <> 'A2P_DECLARED_NUMBER' OR a2p_declaration_ref IS NOT NULL)
);
COMMENT ON TABLE telecom_number_inventory IS 'Doc 10 section 2.4, Doc 09 page A03, SC-179, SC-209. Rupees column replaced by whole paise (FR-01). Visibility: arohha_app sees only numbers assigned to its tenant, and only the non-commercial columns. Unassigned stock and every write belong to arohha_platform.';
CREATE INDEX idx_numbers_assigned_tenant ON telecom_number_inventory(assigned_tenant_id);

CREATE TABLE uploads (
    upload_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    upload_kind VARCHAR(30) NOT NULL
        CHECK (upload_kind IN ('BROCHURE_PDF', 'CATALOG_IMAGE', 'VOICE_NOTE', 'WEBSITE_URL', 'CAMPAIGN_CSV')),
    original_file_name VARCHAR(255),
    content_type VARCHAR(120),
    byte_size BIGINT CHECK (byte_size >= 0),
    -- Null only once erased, or for a website URL ingested without a stored file.
    s3_uri TEXT,
    source_url TEXT,
    ingestion_language VARCHAR(10)
        CHECK (ingestion_language IN ('te-IN', 'hi-IN', 'ta-IN', 'kn-IN', 'ml-IN', 'mr-IN', 'bn-IN', 'en-IN')),
    status VARCHAR(30) NOT NULL DEFAULT 'RECEIVED'
        CHECK (status IN ('RECEIVED', 'PROCESSING', 'EXTRACTED', 'FAILED')),
    created_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT uq_uploads_tenant_id UNIQUE (tenant_id, upload_id),
    CONSTRAINT ck_uploads_erased_state
        CHECK (pii_erased_at IS NULL OR (s3_uri IS NULL AND source_url IS NULL AND original_file_name IS NULL))
);
COMMENT ON TABLE uploads IS 'SC-012. Files and URLs behind Fact-Graph ingestion (Doc 01 SA-01, Doc 09 P01) and campaign lead lists (Doc 09 P05).';
CREATE INDEX idx_uploads_tenant_created ON uploads(tenant_id, created_at DESC);

CREATE TABLE campaigns (
    campaign_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    name VARCHAR(160) NOT NULL,
    call_category VARCHAR(20) NOT NULL CHECK (call_category IN ('PROMOTIONAL', 'SERVICE')),
    -- common.v1.json#/$defs/TraiRoute (SC-209).
    trai_route VARCHAR(25) NOT NULL
        CHECK (trai_route IN ('140', '1600', '1601', 'A2P_DECLARED_NUMBER')),
    a2p_declaration_ref VARCHAR(120),
    fact_graph_id UUID NOT NULL,
    lead_file_upload_id UUID,
    status VARCHAR(30) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'COMPLIANCE_REVIEW', 'SCHEDULED', 'RUNNING', 'PAUSED', 'COMPLETED', 'CANCELLED')),
    scheduled_at TIMESTAMPTZ,
    created_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_campaigns_tenant_id UNIQUE (tenant_id, campaign_id),
    CONSTRAINT fk_campaigns_fact_graph
        FOREIGN KEY (tenant_id, fact_graph_id) REFERENCES tenant_fact_graphs(tenant_id, fact_graph_id) ON DELETE RESTRICT,
    CONSTRAINT fk_campaigns_lead_file
        FOREIGN KEY (tenant_id, lead_file_upload_id) REFERENCES uploads(tenant_id, upload_id) ON DELETE RESTRICT,
    CONSTRAINT ck_campaigns_a2p_before_running
        CHECK (status IN ('DRAFT', 'COMPLIANCE_REVIEW', 'CANCELLED') OR a2p_declaration_ref IS NOT NULL)
);
COMMENT ON TABLE campaigns IS 'SC-012. Outbound campaigns (Doc 09 P05). A campaign cannot be scheduled or run without an A2P declaration reference (SC-203).';
CREATE INDEX idx_campaigns_tenant_status ON campaigns(tenant_id, status);
CREATE TRIGGER trg_campaigns_updated_at
    BEFORE UPDATE ON campaigns
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

-- =============================================================================
-- 4. Call sessions (Doc 10 section 2.4, ADR-005, Doc 07 section 1.1)
-- =============================================================================

CREATE TABLE call_sessions (
    call_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    fact_graph_id UUID NOT NULL,
    voice_model_id VARCHAR(64) NOT NULL REFERENCES voice_model_registry(model_id) ON DELETE RESTRICT,
    campaign_id UUID,

    direction VARCHAR(12) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND', 'WEBRTC_SIM')),
    -- NULL when the network withholds the number, and once erased.
    caller_e164 e164_phone,
    did_or_trunk_e164 VARCHAR(20) NOT NULL,
    sip_diversion_e164 e164_phone,
    -- common.v1.json#/$defs/TraiRoute (SC-209).
    trai_series_route VARCHAR(25) NOT NULL CHECK (trai_series_route IN (
        '140', '1600', '1601', 'A2P_DECLARED_NUMBER',
        'INBOUND_DIVERSION', 'INBOUND_DEDICATED_DID', 'INBOUND_BYOT', 'WEBRTC'
    )),
    a2p_declaration_ref VARCHAR(120),

    call_status VARCHAR(35) NOT NULL CHECK (call_status IN (
        'QUEUED_COMPLIANCE_VERIFIED', 'BLOCKED_BY_COMPLIANCE', 'RINGING', 'IN_PROGRESS',
        'COMPLETED_RESOLVED', 'ESCALATED_NEEDS_YOU', 'MISSED_1601_WA_SENT', 'NO_ANSWER',
        'BYPASSED_TO_HUMAN', 'REJECTED_INSUFFICIENT_FUNDS', 'FAILED'
    )),

    duration_seconds INTEGER NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),

    -- ADR-005. reserved_pulses is persisted asynchronously by the worker after each renewal,
    -- outside the audio path. A rebuild never relies on it being current: it takes the larger
    -- of this and what the renewal schedule allows for the call's elapsed time (SC-266).
    -- last_billing_sync_at is when the persist last happened. The row exists before the first
    -- reservation (SC-266).
    reserved_pulses INTEGER NOT NULL DEFAULT 0 CHECK (reserved_pulses >= 0),
    last_billing_sync_at TIMESTAMPTZ,
    -- The per-pulse price this call settles at. NULL until settlement writes it; the account's
    -- price applies until then. Only the settler writes it (SC-285): arohha_app has no grant on
    -- it, and trg_call_pulse_cost_guard holds a prepaid call to exactly 300 paise.
    pulse_cost_paise BIGINT CHECK (pulse_cost_paise > 0),
    billed_pulses INTEGER NOT NULL DEFAULT 0 CHECK (billed_pulses >= 0),
    charged_amount_paise BIGINT NOT NULL DEFAULT 0 CHECK (charged_amount_paise >= 0),
    settled_at TIMESTAMPTZ,
    settled_by VARCHAR(12) CHECK (settled_by IN ('WORKER', 'RECONCILER')),
    -- From the carrier's call record, when it arrives. Used by the reconciler (ADR-005).
    carrier_answered_seconds INTEGER CHECK (carrier_answered_seconds >= 0),
    -- Set when the reconciler cannot bill a call and flags it in A04 instead of guessing.
    billing_flag VARCHAR(40) CHECK (billing_flag IN ('UNBILLED_NO_EVIDENCE')),

    detected_languages TEXT[] NOT NULL DEFAULT '{}',

    p50_turn_latency_ms INTEGER,
    p95_turn_latency_ms INTEGER,
    barge_in_count INTEGER NOT NULL DEFAULT 0,
    zero_guess_intercepts INTEGER NOT NULL DEFAULT 0,
    live_mos_estimate NUMERIC(3, 2),

    structured_extraction JSONB NOT NULL DEFAULT '{}',
    transcript_redacted JSONB NOT NULL DEFAULT '[]',
    recording_s3_uri TEXT,
    whatsapp_summary_sent BOOLEAN NOT NULL DEFAULT FALSE,

    -- Outbound request details, kept with the queued call until it is dialled (Doc 07 section 1.1).
    dynamic_session_facts JSONB NOT NULL DEFAULT '{}',
    dynamic_fact_types JSONB NOT NULL DEFAULT '{}',
    call_objective TEXT,
    structured_output_schema JSONB,
    missed_call_whatsapp_bridge JSONB,
    webhook_url TEXT CHECK (webhook_url IS NULL OR webhook_url ~ '^https://'),
    from_channel_type VARCHAR(30),
    language_preference VARCHAR(10),
    regional_hint VARCHAR(10),
    scheduled_at TIMESTAMPTZ,

    -- The database's own clock when the row is written (ADR-005 rebuild, SC-266). NOT NULL, and
    -- the column grants below give arohha_app no way to supply it or change it, so the rebuild's
    -- elapsed time never rests on a worker's clock. For a queued outbound call this is the queue
    -- time, which only ever over-estimates the elapsed time.
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT uq_call_sessions_tenant_id UNIQUE (tenant_id, call_id),
    CONSTRAINT fk_call_sessions_fact_graph
        FOREIGN KEY (tenant_id, fact_graph_id) REFERENCES tenant_fact_graphs(tenant_id, fact_graph_id) ON DELETE RESTRICT,
    CONSTRAINT fk_call_sessions_campaign
        FOREIGN KEY (tenant_id, campaign_id) REFERENCES campaigns(tenant_id, campaign_id) ON DELETE RESTRICT,
    -- SC-203: an outbound AI call needs an A2P declaration, unless the gate stopped it.
    CONSTRAINT ck_calls_outbound_needs_a2p_declaration
        CHECK (direction <> 'OUTBOUND' OR call_status = 'BLOCKED_BY_COMPLIANCE' OR a2p_declaration_ref IS NOT NULL),
    CONSTRAINT ck_calls_settled_together
        CHECK ((settled_at IS NULL) = (settled_by IS NULL)),
    CONSTRAINT ck_calls_erased_state
        CHECK (pii_erased_at IS NULL OR (
            caller_e164 IS NULL AND sip_diversion_e164 IS NULL AND recording_s3_uri IS NULL
            AND transcript_redacted = '[]'::jsonb AND structured_extraction = '{}'::jsonb
            AND dynamic_session_facts = '{}'::jsonb
        ))
);
COMMENT ON TABLE call_sessions IS 'Doc 10 section 2.4, Doc 07 section 1.1, ADR-005, SC-086. One row per call attempt. caller_e164 is NULL for a withheld caller and after erasure.';
CREATE INDEX idx_calls_tenant_started ON call_sessions(tenant_id, started_at DESC);
CREATE INDEX idx_calls_tenant_status ON call_sessions(tenant_id, call_status, started_at DESC);
-- Calls whose money is not final (ADR-005). The rebuild, the true-up and the reconciler all read
-- the unsettled calls that could have reserved a pulse, which this index serves.
CREATE INDEX idx_calls_unsettled ON call_sessions(tenant_id, started_at)
    WHERE settled_at IS NULL;

-- SC-284, RT3-10. The only definition of which unsettled calls can have money in flight. A
-- never-answered status with no persisted pulses cannot have reserved one (the worker reserves its
-- first pulse only once the call is answered), so it holds back nothing however long it stays
-- unsettled. Every other unsettled call counts, whatever its persisted count.
CREATE FUNCTION arohha_call_could_have_reserved(p_status VARCHAR, p_reserved_pulses INTEGER)
RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE
AS $$
    SELECT p_reserved_pulses > 0 OR p_status NOT IN (
        'QUEUED_COMPLIANCE_VERIFIED', 'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER',
        'MISSED_1601_WA_SENT', 'REJECTED_INSUFFICIENT_FUNDS'
    );
$$;
REVOKE ALL ON FUNCTION arohha_call_could_have_reserved(VARCHAR, INTEGER) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION arohha_call_could_have_reserved(VARCHAR, INTEGER) TO arohha_platform;

-- SC-285, RT3-11, FR-01. A prepaid call's per-pulse price is exactly 300 paise. SC-267 binds the
-- account; this binds the copy on the call row that the rebuild and the reconciler read. Postpaid
-- custom rates stay. billing_accounts is created further down this file and is schema-qualified so
-- that a search_path cannot point this check at another table.
CREATE FUNCTION arohha_guard_call_pulse_cost() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.pulse_cost_paise IS NOT NULL AND NEW.pulse_cost_paise <> 300 AND EXISTS (
        SELECT 1
        FROM public.billing_accounts AS b
        WHERE b.tenant_id = NEW.tenant_id AND b.billing_mode = 'PREPAID_WALLET'
    )
    THEN
        RAISE EXCEPTION 'call_sessions: a prepaid call''s pulse_cost_paise is exactly 300 (SC-285)'
            USING ERRCODE = 'AH005';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_guard_call_pulse_cost() FROM PUBLIC;
CREATE TRIGGER trg_call_pulse_cost_guard
    BEFORE INSERT OR UPDATE OF pulse_cost_paise ON call_sessions
    FOR EACH ROW EXECUTE FUNCTION arohha_guard_call_pulse_cost();
ALTER TABLE call_sessions ENABLE ALWAYS TRIGGER trg_call_pulse_cost_guard;

CREATE TABLE campaign_leads (
    lead_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    campaign_id UUID NOT NULL,
    phone_e164 e164_phone,
    customer_name VARCHAR(120),
    dynamic_session_facts JSONB NOT NULL DEFAULT '{}',
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'COMPLIANCE_BLOCKED', 'DIALLED', 'ANSWERED', 'NOT_ANSWERED', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    call_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT fk_campaign_leads_campaign
        FOREIGN KEY (tenant_id, campaign_id) REFERENCES campaigns(tenant_id, campaign_id) ON DELETE RESTRICT,
    CONSTRAINT fk_campaign_leads_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    UNIQUE (campaign_id, phone_e164),
    CONSTRAINT ck_leads_contact_present
        CHECK (pii_erased_at IS NOT NULL OR phone_e164 IS NOT NULL),
    CONSTRAINT ck_leads_erased_state
        CHECK (pii_erased_at IS NULL OR (phone_e164 IS NULL AND customer_name IS NULL AND dynamic_session_facts = '{}'::jsonb))
);
COMMENT ON TABLE campaign_leads IS 'SC-012. One row per person a campaign may call (Doc 09 P05).';
CREATE INDEX idx_campaign_leads_status ON campaign_leads(campaign_id, status);

CREATE TABLE needs_you_escalations (
    escalation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    call_id UUID NOT NULL,
    -- NULL for a withheld caller who gave no number, and once erased.
    caller_phone e164_phone,
    caller_language VARCHAR(20) NOT NULL,

    unverified_question_transcript TEXT,
    unverified_question_summary TEXT,
    intent_category VARCHAR(50) NOT NULL,

    status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'OWNER_REPLIED', 'AUTO_CALLBACK_COMPLETED', 'CLOSED')),
    owner_response_text TEXT,
    promoted_to_fact_graph BOOLEAN NOT NULL DEFAULT FALSE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT uq_escalations_tenant_id UNIQUE (tenant_id, escalation_id),
    CONSTRAINT fk_escalations_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT ck_escalations_question_present
        CHECK (pii_erased_at IS NOT NULL OR (unverified_question_transcript IS NOT NULL AND unverified_question_summary IS NOT NULL)),
    CONSTRAINT ck_escalations_erased_state
        CHECK (pii_erased_at IS NULL OR (caller_phone IS NULL AND unverified_question_transcript IS NULL AND unverified_question_summary IS NULL))
);
COMMENT ON TABLE needs_you_escalations IS 'Doc 10 section 2.3, Doc 03 section 4, FR-16.';
CREATE INDEX idx_escalations_tenant_status ON needs_you_escalations(tenant_id, status, created_at DESC);

CREATE TABLE prosody_finetune_dataset (
    sample_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    -- Foreign key per SC-105.
    source_call_id UUID NOT NULL,
    language_pair VARCHAR(30) NOT NULL,
    issue_category VARCHAR(50) NOT NULL,

    original_ai_text TEXT,
    corrected_prosody_markup TEXT,
    audio_slice_s3_uri TEXT,

    training_status VARCHAR(30) NOT NULL DEFAULT 'QUEUED_FROM_LIVE_TAP'
        CHECK (training_status IN ('QUEUED_FROM_LIVE_TAP', 'VERIFIED_BY_LINGUIST', 'APPLIED_TO_LEXICON', 'TRAINED_IN_OPEN_LORA', 'REJECTED')),
    lora_run_id VARCHAR(64),
    flagged_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT fk_prosody_source_call
        FOREIGN KEY (tenant_id, source_call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT ck_prosody_text_present
        CHECK (pii_erased_at IS NOT NULL OR (original_ai_text IS NOT NULL AND corrected_prosody_markup IS NOT NULL)),
    CONSTRAINT ck_prosody_erased_state
        CHECK (pii_erased_at IS NULL OR (original_ai_text IS NULL AND corrected_prosody_markup IS NULL AND audio_slice_s3_uri IS NULL))
);
COMMENT ON TABLE prosody_finetune_dataset IS 'Doc 10 section 2.2, Doc 11 section 3. Internal voice R&D queue: arohha_platform only (Doc 09 A06, A07).';
CREATE INDEX idx_prosody_tenant_created ON prosody_finetune_dataset(tenant_id, created_at DESC);

-- =============================================================================
-- 5. Whole-paise billing, ledger and COGS audit (Doc 10 section 2.5, ADR-005)
-- =============================================================================

CREATE TABLE billing_accounts (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL UNIQUE REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    billing_mode VARCHAR(25) NOT NULL DEFAULT 'PREPAID_WALLET'
        CHECK (billing_mode IN ('PREPAID_WALLET', 'POSTPAID_ENTERPRISE')),

    -- Strictly whole paise: 600 paise/min (₹6.00/min) = 300 paise per 30-second pulse (FR-01).
    rate_per_minute_paise BIGINT NOT NULL DEFAULT 600
        CHECK (rate_per_minute_paise % 2 = 0 AND rate_per_minute_paise > 0),
    pulse_duration_seconds INTEGER NOT NULL DEFAULT 30
        CHECK (pulse_duration_seconds = 30),
    pulse_cost_paise BIGINT GENERATED ALWAYS AS (rate_per_minute_paise / 2) STORED,

    -- SC-026: a reporting copy of the ledger balance, updated by the settler. It never
    -- authorizes spending. The ledger is the only system of record.
    wallet_balance_paise BIGINT NOT NULL DEFAULT 0,
    credit_limit_paise BIGINT NOT NULL DEFAULT 0 CHECK (credit_limit_paise >= 0),
    auto_recharge_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_recharge_threshold_paise BIGINT NOT NULL DEFAULT 12000 CHECK (auto_recharge_threshold_paise >= 0),
    auto_recharge_amount_paise BIGINT NOT NULL DEFAULT 120000 CHECK (auto_recharge_amount_paise >= 0),
    razorpay_mandate_id VARCHAR(120),
    gstin VARCHAR(20),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_billing_prepaid_has_no_credit
        CHECK (billing_mode <> 'PREPAID_WALLET' OR credit_limit_paise = 0),
    -- SC-267, FR-01: the retail prepaid wallet is exactly ₹6.00/min, so exactly 300 paise per pulse.
    -- Custom rates are for postpaid contracts only.
    CONSTRAINT ck_billing_prepaid_rate_is_600
        CHECK (billing_mode <> 'PREPAID_WALLET' OR rate_per_minute_paise = 600)
);
COMMENT ON TABLE billing_accounts IS 'Doc 10 section 2.5, Doc 05 section 4, SC-007, SC-026, SC-027. Per-tenant rate and reporting balance.';
CREATE TRIGGER trg_billing_accounts_updated_at
    BEFORE UPDATE ON billing_accounts
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

CREATE TABLE ledger_journal_entries (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Orders entries within a tenant. Each tenant's entries are written under a row lock on
    -- its billing_accounts row, so this order is the order balance_after_paise was computed.
    entry_seq BIGINT GENERATED ALWAYS AS IDENTITY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    reference_type VARCHAR(35) NOT NULL CHECK (reference_type IN (
        'CALL_SETTLEMENT', 'WALLET_TOPUP', 'PAYMENT_REFUND', 'MANUAL_ADJUSTMENT', 'REVERSAL'
    )),
    reference_id UUID NOT NULL,
    debit_account VARCHAR(50) NOT NULL CHECK (debit_account ~ '^[A-Z][A-Z0-9_]{2,49}$'),
    credit_account VARCHAR(50) NOT NULL CHECK (credit_account ~ '^[A-Z][A-Z0-9_]{2,49}$'),
    amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
    balance_after_paise BIGINT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- ADR-005: settlement and top-up posting is idempotent because of this constraint.
    CONSTRAINT uq_ledger_reference UNIQUE (reference_type, reference_id),
    CONSTRAINT ck_ledger_two_sided CHECK (debit_account <> credit_account)
);
COMMENT ON TABLE ledger_journal_entries IS 'Doc 10 section 2.5, ADR-005, SC-015, SC-026. The system of record for money. Append-only for every role: corrections are new REVERSAL entries. A call settlement posts one entry: debit CUSTOMER_WALLET, credit REVENUE_VOICE_PULSES. A top-up posts one entry: debit PAYMENT_GATEWAY_CLEARING, credit CUSTOMER_WALLET.';
CREATE INDEX idx_ledger_tenant_created ON ledger_journal_entries(tenant_id, created_at DESC);
CREATE INDEX idx_ledger_tenant_seq ON ledger_journal_entries(tenant_id, entry_seq DESC);
-- FOR EACH STATEMENT on purpose: a BEFORE ROW trigger would not fire at all if row-level
-- security left zero rows visible. ENABLE ALWAYS makes it fire under session_replication_role too.
CREATE TRIGGER trg_ledger_immutable
    BEFORE UPDATE OR DELETE OR TRUNCATE ON ledger_journal_entries
    FOR EACH STATEMENT EXECUTE FUNCTION arohha_block_mutation('SC-015: the ledger is append-only, post a reversing entry');
ALTER TABLE ledger_journal_entries ENABLE ALWAYS TRIGGER trg_ledger_immutable;

CREATE TABLE call_cogs_audit (
    call_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    call_duration_seconds INTEGER NOT NULL CHECK (call_duration_seconds >= 0),
    billed_pulses INTEGER NOT NULL CHECK (billed_pulses >= 0),
    retail_revenue_paise BIGINT NOT NULL CHECK (retail_revenue_paise >= 0),

    -- Vendor costs in subpaise: 1 paisa = 10,000 subpaise (SC-009). Each is the cost of one
    -- layer for this one call, as a whole number of subpaise.
    telco_cost_subpaise BIGINT NOT NULL,
    asr_cost_subpaise BIGINT NOT NULL,
    llm_cost_subpaise BIGINT NOT NULL,
    tts_cost_subpaise BIGINT NOT NULL,
    infra_cost_subpaise BIGINT NOT NULL,
    whatsapp_cost_subpaise BIGINT NOT NULL,
    -- Sum of the six layers above. Replaces Doc 10's NUMERIC total_cogs_paise: whole subpaise
    -- carry the same four decimal digits of a paisa without a fractional type.
    total_cogs_subpaise BIGINT NOT NULL,

    -- Per-unit inputs for A04 (SC-009).
    telco_pulses INTEGER NOT NULL CHECK (telco_pulses >= 0),
    asr_audio_seconds NUMERIC(12, 3) NOT NULL CHECK (asr_audio_seconds >= 0),
    asr_speech_seconds NUMERIC(12, 3) NOT NULL CHECK (asr_speech_seconds >= 0),
    llm_input_tokens_uncached BIGINT NOT NULL CHECK (llm_input_tokens_uncached >= 0),
    llm_input_tokens_cached BIGINT NOT NULL CHECK (llm_input_tokens_cached >= 0),
    llm_output_tokens BIGINT NOT NULL CHECK (llm_output_tokens >= 0),
    llm_model_id VARCHAR(80) NOT NULL,
    tts_characters BIGINT NOT NULL CHECK (tts_characters >= 0),
    tts_provider VARCHAR(40) NOT NULL,
    infra_worker_seconds NUMERIC(12, 3) NOT NULL CHECK (infra_worker_seconds >= 0),
    whatsapp_templates_sent INTEGER NOT NULL CHECK (whatsapp_templates_sent >= 0),
    rate_card_version VARCHAR(40) NOT NULL,

    gross_margin_percentage NUMERIC(5, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_cogs_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT ck_cogs_total_is_sum_of_layers
        CHECK (total_cogs_subpaise = telco_cost_subpaise + asr_cost_subpaise + llm_cost_subpaise
               + tts_cost_subpaise + infra_cost_subpaise + whatsapp_cost_subpaise)
);
COMMENT ON TABLE call_cogs_audit IS 'Doc 10 section 2.5, Doc 05 section 2, Doc 09 A04, SC-009. Per-call vendor cost audit. 1 paisa = 10,000 subpaise. Internal: arohha_platform only.';
CREATE INDEX idx_cogs_tenant_created ON call_cogs_audit(tenant_id, created_at DESC);

CREATE TABLE payments (
    payment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    provider VARCHAR(40) NOT NULL DEFAULT 'RAZORPAY'
        CHECK (provider IN ('RAZORPAY', 'MOCK_PROVIDER_NOT_FOR_PROD')),
    provider_order_id VARCHAR(120),
    provider_payment_id VARCHAR(120),
    amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
    purpose VARCHAR(30) NOT NULL CHECK (purpose IN ('WALLET_TOPUP', 'AUTO_RECHARGE', 'INVOICE_SETTLEMENT')),
    status VARCHAR(20) NOT NULL DEFAULT 'CREATED'
        CHECK (status IN ('CREATED', 'AUTHORIZED', 'CAPTURED', 'FAILED', 'REFUNDED')),
    captured_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- A replayed gateway webhook cannot create a second payment.
    UNIQUE (provider, provider_payment_id),
    CONSTRAINT ck_payments_captured_has_time
        CHECK (status <> 'CAPTURED' OR captured_at IS NOT NULL)
);
COMMENT ON TABLE payments IS 'SC-012. UPI and mandate payments (Doc 05, Doc 09 P07). Razorpay is a tagged mock in Phase 0 (FR-10).';
CREATE INDEX idx_payments_tenant_created ON payments(tenant_id, created_at DESC);
CREATE TRIGGER trg_payments_updated_at
    BEFORE UPDATE ON payments
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

CREATE TABLE gst_invoices (
    invoice_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    invoice_number VARCHAR(40) NOT NULL UNIQUE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    buyer_gstin VARCHAR(20),
    place_of_supply VARCHAR(40) NOT NULL,
    taxable_value_paise BIGINT NOT NULL CHECK (taxable_value_paise >= 0),
    cgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (cgst_paise >= 0),
    sgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (sgst_paise >= 0),
    igst_paise BIGINT NOT NULL DEFAULT 0 CHECK (igst_paise >= 0),
    total_paise BIGINT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'ISSUED', 'CANCELLED')),
    document_s3_uri TEXT,
    issued_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_invoices_total_is_sum
        CHECK (total_paise = taxable_value_paise + cgst_paise + sgst_paise + igst_paise),
    CONSTRAINT ck_invoices_period CHECK (period_end >= period_start)
);
COMMENT ON TABLE gst_invoices IS 'SC-013. Monthly GST tax invoices (Doc 09 P07). Whether ₹6.00/min includes GST is SC-075, a founder decision; this table works either way.';
CREATE INDEX idx_invoices_tenant_period ON gst_invoices(tenant_id, period_start DESC);

-- =============================================================================
-- 6. DPDP consent ledger and erasure (Doc 10 section 2.6, ADR-007 draft in SC-040)
-- =============================================================================

CREATE TABLE data_principal_keys (
    -- The principal: one per pairing of tenant and phone number (ADR-007 section 4).
    data_principal_key_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    -- HMAC(K_lookup, E.164): answers "do we already know this number?". NULL once destroyed.
    phone_lookup_hash hex_digest_64,
    -- The per-principal key K_P, wrapped by KMS. NULL once destroyed: erasure (SC-040, ADR-007).
    wrapped_key BYTEA,
    kms_key_ref VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE', 'RESTRICTED', 'DESTROYED')),
    -- Latest processing of this person's data: the Rule 8(3) one-year floor runs from here.
    last_processing_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    destroyed_at TIMESTAMPTZ,
    destroyed_reason VARCHAR(100),

    CONSTRAINT uq_principal_keys_tenant_id UNIQUE (tenant_id, data_principal_key_id),
    CONSTRAINT ck_principal_key_destruction
        CHECK ((destroyed_at IS NULL) = (wrapped_key IS NOT NULL)
               AND (destroyed_at IS NULL) = (phone_lookup_hash IS NOT NULL)
               AND (status = 'DESTROYED') = (destroyed_at IS NOT NULL))
);
COMMENT ON TABLE data_principal_keys IS 'SC-013, SC-040 (proposed), SC-233, ADR-007 sections 4 and 11. Per-principal encryption keys. Erasure destroys the key: wrapped_key and phone_lookup_hash become NULL together and can never be set again (see trg_principal_key_transition). Rows are never deleted while the consent ledger references them.';

-- One active key per tenant and number. A key restricted by a pending erasure keeps its hash,
-- so a later call from that number can get a new key while the old one waits (ADR-007 section 10).
CREATE UNIQUE INDEX uq_principal_keys_active_lookup
    ON data_principal_keys(tenant_id, phone_lookup_hash)
    WHERE status = 'ACTIVE';

-- Once destroyed, a key stays destroyed. The identity of the row never changes, and key material
-- can only be removed, never replaced.
CREATE FUNCTION arohha_guard_principal_key() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.destroyed_at IS NOT NULL
        OR NEW.data_principal_key_id <> OLD.data_principal_key_id
        OR NEW.tenant_id <> OLD.tenant_id
        OR NEW.kms_key_ref <> OLD.kms_key_ref
        OR NEW.created_at <> OLD.created_at
        OR (NEW.wrapped_key IS NOT NULL AND NEW.wrapped_key <> OLD.wrapped_key)
        OR (NEW.phone_lookup_hash IS NOT NULL AND NEW.phone_lookup_hash <> OLD.phone_lookup_hash)
    THEN
        RAISE EXCEPTION 'data_principal_keys: only one-way key destruction is allowed (SC-040)'
            USING ERRCODE = 'AH002';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_guard_principal_key() FROM PUBLIC;
CREATE TRIGGER trg_principal_key_transition
    BEFORE UPDATE ON data_principal_keys
    FOR EACH ROW EXECUTE FUNCTION arohha_guard_principal_key();
ALTER TABLE data_principal_keys ENABLE ALWAYS TRIGGER trg_principal_key_transition;

CREATE TABLE dpdp_consent_audit_ledger (
    consent_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    -- The opaque token HMAC(K_P_mac, E.164) (SC-041, ADR-007 section 4), ciphertext under the
    -- per-principal key, and that key's id. No plaintext personal data. NULL together for a
    -- withheld caller.
    data_principal_phone_hash hex_digest_64,
    data_principal_phone_encrypted BYTEA,
    data_principal_key_id UUID,
    call_id UUID NOT NULL,
    direction VARCHAR(12) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND', 'WEBRTC_SIM')),
    trai_series_used VARCHAR(25) NOT NULL CHECK (trai_series_used IN (
        '140', '1600', '1601', 'A2P_DECLARED_NUMBER',
        'INBOUND_DIVERSION', 'INBOUND_DEDICATED_DID', 'INBOUND_BYOT', 'WEBRTC'
    )),
    -- Optional and not per call (SC-008, SC-209).
    dl_template_id VARCHAR(64),
    a2p_declaration_ref VARCHAR(120),
    -- Written from the actual playout event, no defaults (SC-018).
    ai_disclosure_played BOOLEAN NOT NULL,
    disclosure_timestamp_ms INTEGER NOT NULL CHECK (disclosure_timestamp_ms >= 0),
    -- A closed set, so this metadata cannot acquire personal data by accident (ADR-007 section 5).
    consent_purpose VARCHAR(100) NOT NULL CHECK (consent_purpose IN (
        'INBOUND_SERVICE_ENQUIRY', 'APPOINTMENT_BOOKING', 'APPOINTMENT_REMINDER', 'COD_VERIFICATION',
        'DELIVERY_COORDINATION', 'PAYMENT_REMINDER', 'LEAD_QUALIFICATION', 'PROMOTIONAL_OUTREACH',
        'CALLBACK_FOLLOW_UP', 'CALL_LAB_TEST'
    )),
    -- HMAC-SHA256 chain per tenant (SC-081, ADR-007 section 7): prev_signature is the previous
    -- row's signature, or 64 zeros for the first row, and the signature covers a canonical
    -- payload of the fields ADR-007 section 7 lists. The chain binds the opaque token but never
    -- the phone number or its ciphertext, and no field it covers changes on erasure, so it stays
    -- verifiable afterwards.
    chain_seq BIGINT NOT NULL CHECK (chain_seq >= 1),
    prev_signature hex_digest_64 NOT NULL,
    chain_key_version INTEGER NOT NULL CHECK (chain_key_version >= 1),
    consent_artifact_signature hex_digest_64 NOT NULL,
    -- Set by the application per purpose; no 7-year default (SC-207).
    retention_expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_consent_chain_seq UNIQUE (tenant_id, chain_seq),
    CONSTRAINT fk_consent_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT fk_consent_principal_key
        FOREIGN KEY (tenant_id, data_principal_key_id) REFERENCES data_principal_keys(tenant_id, data_principal_key_id) ON DELETE RESTRICT,
    CONSTRAINT ck_consent_principal_fields_together
        CHECK ((data_principal_phone_hash IS NULL) = (data_principal_phone_encrypted IS NULL)
               AND (data_principal_phone_hash IS NULL) = (data_principal_key_id IS NULL)),
    CONSTRAINT ck_consent_chain_start
        CHECK ((chain_seq = 1) = (prev_signature::text = repeat('0', 64))),
    CONSTRAINT ck_consent_outbound_needs_a2p_declaration
        CHECK (direction <> 'OUTBOUND' OR a2p_declaration_ref IS NOT NULL)
);
COMMENT ON TABLE dpdp_consent_audit_ledger IS 'Doc 10 section 2.6, Doc 06 section 4.3, ADR-007 sections 5, 7 and 11, SC-008, SC-015, SC-016, SC-018, SC-041, SC-080, SC-081, SC-082, SC-207, SC-209, SC-233. Append-only for every role. Stores no plaintext personal data, and the chain covers neither the phone number nor its ciphertext. Erasure requests live in dpdp_erasure_requests.';
CREATE INDEX idx_consent_phone_hash ON dpdp_consent_audit_ledger(tenant_id, data_principal_phone_hash, created_at DESC);
CREATE TRIGGER trg_consent_immutable
    BEFORE UPDATE OR DELETE OR TRUNCATE ON dpdp_consent_audit_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION arohha_block_mutation('SC-015: the consent ledger is append-only');
ALTER TABLE dpdp_consent_audit_ledger ENABLE ALWAYS TRIGGER trg_consent_immutable;

CREATE TABLE dpdp_erasure_requests (
    request_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    -- A reference to the principal, never the number (ADR-007 section 6).
    data_principal_key_id UUID NOT NULL,
    request_source VARCHAR(30) NOT NULL
        CHECK (request_source IN ('DATA_PRINCIPAL', 'TENANT_OWNER', 'CONSENT_MANAGER', 'ARCHIVAL_POLICY')),
    -- ADR-007 section 6: restricted at once, destroyed when the one-year floor ends (SC-207).
    status VARCHAR(30) NOT NULL DEFAULT 'RECEIVED'
        CHECK (status IN ('RECEIVED', 'RESTRICTED', 'SCHEDULED', 'DESTROYED', 'VERIFIED', 'REJECTED')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    restricted_at TIMESTAMPTZ,
    -- max(now, latest processing + floor). A named law can extend it (legal_hold_citation).
    destroy_at TIMESTAMPTZ,
    destroyed_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    legal_hold_citation VARCHAR(300),
    handled_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    rejection_reason TEXT,

    CONSTRAINT fk_erasure_principal_key
        FOREIGN KEY (tenant_id, data_principal_key_id) REFERENCES data_principal_keys(tenant_id, data_principal_key_id) ON DELETE RESTRICT,
    CONSTRAINT ck_erasure_restriction_recorded
        CHECK (status IN ('RECEIVED', 'REJECTED') OR restricted_at IS NOT NULL),
    CONSTRAINT ck_erasure_schedule_recorded
        CHECK (status NOT IN ('SCHEDULED', 'DESTROYED', 'VERIFIED') OR destroy_at IS NOT NULL),
    CONSTRAINT ck_erasure_destruction_recorded
        CHECK ((status IN ('DESTROYED', 'VERIFIED')) = (destroyed_at IS NOT NULL)),
    CONSTRAINT ck_erasure_verification_recorded
        CHECK ((status = 'VERIFIED') = (verified_at IS NOT NULL))
);
COMMENT ON TABLE dpdp_erasure_requests IS 'SC-013, SC-016, SC-207, SC-233, ADR-007 sections 6 and 11. Erasure requests, moved out of the immutable consent ledger (Doc 06 section 4.3, Doc 09 A05). Holds a principal reference, never the number.';
CREATE INDEX idx_erasure_tenant_status ON dpdp_erasure_requests(tenant_id, status, requested_at DESC);

-- SC-268, RT2-03. VERIFIED is reached only after the step 6 checks (ADR-007 section 6), and the
-- arohha_platform column grant on status cannot say that. A move to VERIFIED needs a DESTROYED
-- request and its DPDP_ERASURE_VERIFIED audit row, which mark_verified writes earlier in the same
-- transaction. A VERIFIED request stays VERIFIED. audit_logs is created further down this file and
-- is schema-qualified so that a search_path cannot point this check at another table.
CREATE FUNCTION arohha_guard_erasure_verified() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'VERIFIED'
        AND (NEW.status IS DISTINCT FROM OLD.status OR NEW.verified_at IS DISTINCT FROM OLD.verified_at)
    THEN
        RAISE EXCEPTION 'dpdp_erasure_requests: a VERIFIED request stays VERIFIED (SC-268)'
            USING ERRCODE = 'AH004';
    END IF;
    IF NEW.status = 'VERIFIED' AND OLD.status <> 'VERIFIED' AND (
        OLD.status <> 'DESTROYED'
        OR NOT EXISTS (
            SELECT 1
            FROM public.audit_logs AS a
            WHERE a.tenant_id = NEW.tenant_id
              AND a.action = 'DPDP_ERASURE_VERIFIED'
              AND a.target_kind = 'dpdp_erasure_request'
              AND a.target_id = NEW.request_id::text
        )
    )
    THEN
        RAISE EXCEPTION 'dpdp_erasure_requests: VERIFIED needs a DESTROYED request and its DPDP_ERASURE_VERIFIED audit row (SC-268)'
            USING ERRCODE = 'AH004';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_guard_erasure_verified() FROM PUBLIC;
CREATE TRIGGER trg_erasure_verified_guard
    BEFORE UPDATE ON dpdp_erasure_requests
    FOR EACH ROW EXECUTE FUNCTION arohha_guard_erasure_verified();
ALTER TABLE dpdp_erasure_requests ENABLE ALWAYS TRIGGER trg_erasure_verified_guard;

CREATE TABLE loopback_verifications (
    verification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    owner_e164 e164_phone,
    ingress_e164 e164_phone NOT NULL,
    carrier_operator VARCHAR(20)
        CHECK (carrier_operator IN ('JIO', 'AIRTEL', 'VI', 'BSNL', 'SIP_BYOT')),
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'DIALLING', 'HEADER_RECEIVED', 'HEADER_STRIPPED', 'FAILED')),
    diversion_header_present BOOLEAN,
    history_info_present BOOLEAN,
    parsed_forwarded_e164 e164_phone,
    parsed_reason VARCHAR(20),
    -- Measured at the SIP router, including the network hop to Redis (SC-005). Never a default.
    redis_lookup_latency_us INTEGER CHECK (redis_lookup_latency_us >= 0),
    assigned_number_id UUID REFERENCES telecom_number_inventory(number_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT ck_loopback_owner_present
        CHECK (pii_erased_at IS NOT NULL OR owner_e164 IS NOT NULL),
    CONSTRAINT ck_loopback_erased_state
        CHECK (pii_erased_at IS NULL OR (owner_e164 IS NULL AND parsed_forwarded_e164 IS NULL))
);
COMMENT ON TABLE loopback_verifications IS 'SC-013. Automated forwarding verification calls and their parsed SIP headers (Doc 04 section 2.1, Doc 09 P04 mode D, SC-173).';
CREATE INDEX idx_loopback_tenant_created ON loopback_verifications(tenant_id, created_at DESC);

CREATE TABLE recipient_preferences (
    preference_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    -- HMAC(K_lookup, E.164) (ADR-007 section 4), never the number. The compliance gate computes
    -- it from the number it is about to dial. NULL only once erased.
    phone_lookup_hash hex_digest_64,

    -- TCCCPR Schedule-II time bands this recipient allows for promotional calls (SC-202). Stated
    -- on every row, with no default: 00-06, 06-08, 08-10 and 21-24 are off unless the recipient
    -- switched them on, and an empty list means no promotional band at all.
    promotional_bands_on TEXT[] NOT NULL
        CHECK (promotional_bands_on <@ ARRAY[
            'BAND_00_06', 'BAND_06_08', 'BAND_08_10', 'BAND_10_12', 'BAND_12_14',
            'BAND_14_16', 'BAND_16_18', 'BAND_18_21', 'BAND_21_24'
        ]::text[]),

    -- What this recipient has refused. No defaults: a writer states each one, because a default
    -- of "not opted out" would quietly permit calls nobody checked (the SC-018 rule).
    promotional_opt_out BOOLEAN NOT NULL,
    promotional_opted_out_at TIMESTAMPTZ,
    service_opt_out BOOLEAN NOT NULL,
    service_opted_out_at TIMESTAMPTZ,
    whatsapp_opt_out BOOLEAN NOT NULL,
    whatsapp_opted_out_at TIMESTAMPTZ,

    -- Where this record came from (SC-210; TCCCPR Regulation 2(y) explicit consent and 2(bb)
    -- relationship; RECIPIENT_REQUEST is the recipient telling us directly).
    consent_source VARCHAR(40) NOT NULL CHECK (consent_source IN (
        'EXPLICIT_CONSENT_REGISTERED', 'INQUIRY_WRITTEN_OR_DIGITAL', 'APPLICATION',
        'EXISTING_RELATIONSHIP', 'RECIPIENT_REQUEST', 'TENANT_RECORD'
    )),
    -- An external identifier only, such as a consent-register id. Never free text.
    consent_reference VARCHAR(120) CHECK (consent_reference ~ '^[A-Za-z0-9._:-]+$'),
    consent_recorded_at TIMESTAMPTZ NOT NULL,
    consent_expires_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT uq_recipient_preferences_lookup UNIQUE (tenant_id, phone_lookup_hash),
    CONSTRAINT ck_recipient_lookup_until_erased
        CHECK ((pii_erased_at IS NULL) = (phone_lookup_hash IS NOT NULL)),
    -- A recipient who opted out of promotional calls has no promotional band left on.
    CONSTRAINT ck_recipient_promotional_opt_out_clears_bands
        CHECK (NOT promotional_opt_out OR cardinality(promotional_bands_on) = 0),
    CONSTRAINT ck_recipient_promotional_opt_out_recorded
        CHECK (promotional_opt_out = (promotional_opted_out_at IS NOT NULL)),
    CONSTRAINT ck_recipient_service_opt_out_recorded
        CHECK (service_opt_out = (service_opted_out_at IS NOT NULL)),
    CONSTRAINT ck_recipient_whatsapp_opt_out_recorded
        CHECK (whatsapp_opt_out = (whatsapp_opted_out_at IS NOT NULL)),
    -- An inquiry or application only permits calls for a limited time (Regulation 2(bb)).
    CONSTRAINT ck_recipient_limited_consent_expires
        CHECK (consent_source NOT IN ('INQUIRY_WRITTEN_OR_DIGITAL', 'APPLICATION') OR consent_expires_at IS NOT NULL),
    CONSTRAINT ck_recipient_expiry_after_recording
        CHECK (consent_expires_at IS NULL OR consent_expires_at > consent_recorded_at)
);
COMMENT ON TABLE recipient_preferences IS 'SC-202, SC-210, Doc 06 section 2, engineering/vendor-check/05-regulatory.md Q3. Per-recipient promotional time bands, opt-outs and where consent came from, read by the outbound compliance gate. Holds a keyed phone hash, never the number. Operator DND scrubbing stays with the operator; this table records what the recipient told this tenant.';
CREATE TRIGGER trg_recipient_preferences_updated_at
    BEFORE UPDATE ON recipient_preferences
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

-- =============================================================================
-- 7. API keys, tools, webhooks, integrations and messaging (Docs 07, 09)
-- =============================================================================

CREATE TABLE enterprise_mcp_tools (
    tool_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    tool_name VARCHAR(80) NOT NULL CHECK (tool_name ~ '^[a-z][a-z0-9_]{1,63}$'),
    description TEXT NOT NULL,
    transport VARCHAR(25) NOT NULL DEFAULT 'HTTP'
        CHECK (transport IN ('HTTP', 'MCP_STREAMABLE_HTTP')),
    endpoint_url TEXT NOT NULL CHECK (endpoint_url ~ '^https://'),
    hmac_secret_encrypted BYTEA NOT NULL,
    timeout_ms INTEGER NOT NULL DEFAULT 1500 CHECK (timeout_ms BETWEEN 100 AND 1500),
    acoustic_filler_threshold_ms INTEGER NOT NULL DEFAULT 450 CHECK (acoustic_filler_threshold_ms BETWEEN 0 AND 1500),
    safe_to_prefetch BOOLEAN NOT NULL DEFAULT FALSE,
    parameters_schema JSONB NOT NULL,
    -- SC-087: Doc 07 names. Only mapped fields may be spoken (SC-003).
    response_mapping JSONB NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (tenant_id, tool_name),
    CONSTRAINT uq_tools_tenant_id UNIQUE (tenant_id, tool_id)
);
COMMENT ON TABLE enterprise_mcp_tools IS 'Doc 10 section 2.6, Doc 07 section 3.1, tools.v1.json, SC-055, SC-087, SC-089, SC-090. HTTPS only. Address-range refusal happens at registration and at connect time in the tool runner.';

CREATE TABLE mcp_tool_invocations (
    invocation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    call_id UUID NOT NULL,
    tool_id UUID NOT NULL,
    -- tools.v1.json#/$defs/ToolInvocationOutcome.
    outcome VARCHAR(20) NOT NULL
        CHECK (outcome IN ('OK', 'TIMEOUT', 'HTTP_ERROR', 'SCHEMA_INVALID', 'BLOCKED_URL')),
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    filler_played BOOLEAN NOT NULL,
    http_status INTEGER,
    request_redacted JSONB,
    response_mapped JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT fk_invocations_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT fk_invocations_tool
        FOREIGN KEY (tenant_id, tool_id) REFERENCES enterprise_mcp_tools(tenant_id, tool_id) ON DELETE RESTRICT,
    CONSTRAINT ck_invocations_erased_state
        CHECK (pii_erased_at IS NULL OR (request_redacted IS NULL AND response_mapped IS NULL))
);
COMMENT ON TABLE mcp_tool_invocations IS 'SC-013. One row per mid-call tool attempt: outcome, latency, whether the filler played (Doc 07 section 3.2, Doc 09 P04 mode E).';
CREATE INDEX idx_invocations_call ON mcp_tool_invocations(tenant_id, call_id);

-- SC-270, RT2-07. The only update this table takes is erasure, and it goes one way. On a live row
-- the content may be cleared but never replaced. Once a row is erased pii_erased_at never changes.
-- ck_invocations_erased_state refuses content written back onto an erased row.
CREATE FUNCTION arohha_guard_invocation_erasure() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (OLD.pii_erased_at IS NOT NULL AND NEW.pii_erased_at IS DISTINCT FROM OLD.pii_erased_at)
        OR (OLD.pii_erased_at IS NULL AND (
            (NEW.request_redacted IS NOT NULL AND NEW.request_redacted IS DISTINCT FROM OLD.request_redacted)
            OR (NEW.response_mapped IS NOT NULL AND NEW.response_mapped IS DISTINCT FROM OLD.response_mapped)
        ))
    THEN
        RAISE EXCEPTION 'mcp_tool_invocations: content can only move to its erased state, one way (SC-270)'
            USING ERRCODE = 'AH003';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_guard_invocation_erasure() FROM PUBLIC;
CREATE TRIGGER trg_invocation_erasure_only
    BEFORE UPDATE ON mcp_tool_invocations
    FOR EACH ROW EXECUTE FUNCTION arohha_guard_invocation_erasure();
ALTER TABLE mcp_tool_invocations ENABLE ALWAYS TRIGGER trg_invocation_erasure_only;

CREATE TABLE api_keys (
    key_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    name VARCHAR(120) NOT NULL,
    key_prefix VARCHAR(24) NOT NULL,
    -- Hex digest of the full key. The key itself is shown once and never stored.
    key_hash hex_digest_64 NOT NULL UNIQUE,
    scopes TEXT[] NOT NULL DEFAULT '{}',
    last_used_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_by UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE api_keys IS 'SC-012, Doc 09 P07, api-gateway design. Hashed API keys (arohha_live_...). Looked up before a tenant is known through arohha_resolve_api_key.';
CREATE INDEX idx_api_keys_tenant ON api_keys(tenant_id);

CREATE TABLE webhook_endpoints (
    webhook_endpoint_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    url TEXT NOT NULL CHECK (url ~ '^https://'),
    events TEXT[] NOT NULL,
    signing_secret_encrypted BYTEA NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    disabled_at TIMESTAMPTZ,

    CONSTRAINT uq_webhook_endpoints_tenant_id UNIQUE (tenant_id, webhook_endpoint_id)
);
COMMENT ON TABLE webhook_endpoints IS 'SC-012, Doc 07 section 2, webhooks.v1.json, SC-085, SC-090. HTTPS only.';
CREATE INDEX idx_webhook_endpoints_tenant ON webhook_endpoints(tenant_id);

CREATE TABLE integrations (
    integration_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    provider VARCHAR(30) NOT NULL
        CHECK (provider IN ('SHOPIFY', 'WOOCOMMERCE', 'ZOHO_CRM', 'LEADSQUARED', 'FRESHDESK', 'PRACTO', 'HEALTHPLIX')),
    status VARCHAR(20) NOT NULL DEFAULT 'CONNECTED'
        CHECK (status IN ('CONNECTED', 'PAUSED', 'ERROR', 'DISCONNECTED')),
    credentials_encrypted BYTEA,
    config JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (tenant_id, provider)
);
COMMENT ON TABLE integrations IS 'SC-012, Doc 01 section 3, Doc 09 P07 tab 1. Native connectors.';
CREATE TRIGGER trg_integrations_updated_at
    BEFORE UPDATE ON integrations
    FOR EACH ROW EXECUTE FUNCTION arohha_set_updated_at();

CREATE TABLE whatsapp_messages (
    message_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    direction VARCHAR(10) NOT NULL CHECK (direction IN ('OUTBOUND', 'INBOUND')),
    card_type VARCHAR(30) NOT NULL CHECK (card_type IN (
        'NEEDS_YOU_OWNER', 'OWNER_REPLY', 'CUSTOMER_CONFIRMATION', 'MISSED_SERVICE_CALL',
        'POST_CALL_SUMMARY', 'WALLET_EMPTY_ALERT'
    )),
    peer_e164 e164_phone,
    template_name VARCHAR(80),
    -- Local mock tag or the live adapter name, kept with the message (FR-09).
    provider VARCHAR(40) NOT NULL,
    provider_message_id VARCHAR(120),
    payload JSONB NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED'
        CHECK (status IN ('QUEUED', 'SENT', 'DELIVERED', 'READ', 'FAILED', 'RECEIVED')),
    call_id UUID,
    escalation_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT fk_whatsapp_call
        FOREIGN KEY (tenant_id, call_id) REFERENCES call_sessions(tenant_id, call_id) ON DELETE RESTRICT,
    CONSTRAINT fk_whatsapp_escalation
        FOREIGN KEY (tenant_id, escalation_id) REFERENCES needs_you_escalations(tenant_id, escalation_id) ON DELETE RESTRICT,
    CONSTRAINT ck_whatsapp_erased_state
        CHECK (pii_erased_at IS NULL OR (peer_e164 IS NULL AND payload = '{}'::jsonb))
);
COMMENT ON TABLE whatsapp_messages IS 'SC-012, FR-09, FR-13, FR-16, whatsapp-cards.v1.json. Outbound and inbound cards, logged by the local WhatsApp mock until live traffic is approved.';
CREATE INDEX idx_whatsapp_tenant_created ON whatsapp_messages(tenant_id, created_at DESC);

CREATE TABLE idempotency_keys (
    idempotency_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    operation VARCHAR(60) NOT NULL,
    idempotency_key VARCHAR(200) NOT NULL,
    request_hash hex_digest_64 NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS' CHECK (status IN ('IN_PROGRESS', 'COMPLETED')),
    response_code INTEGER,
    response_body JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,

    CONSTRAINT uq_idempotency_per_tenant UNIQUE (tenant_id, operation, idempotency_key)
);
COMMENT ON TABLE idempotency_keys IS 'SC-012. Idempotent POST /v1/calls and vendor webhook replay protection (Doc 07 section 1.1). Stores a hash of the request. response_body can hold personal data until the row expires; expired rows are purged by arohha_platform.';
CREATE INDEX idx_idempotency_expires ON idempotency_keys(expires_at);

CREATE TABLE audit_logs (
    log_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- NULL for platform-level actions that belong to no tenant. Only arohha_platform can read those.
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    actor_user_id UUID REFERENCES users_rbac(user_id) ON DELETE RESTRICT,
    actor_kind VARCHAR(20) NOT NULL CHECK (actor_kind IN ('USER', 'API_KEY', 'SERVICE')),
    action VARCHAR(100) NOT NULL,
    target_kind VARCHAR(60),
    target_id VARCHAR(100),
    reason TEXT,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE audit_logs IS 'SC-012, SC-039. Who did what and why. Holds no personal data (actor ids and references only). arohha_app and arohha_platform can only add rows and read them; neither can change or remove one. Rows with tenant_id NULL are readable only by arohha_platform.';
CREATE INDEX idx_audit_tenant_created ON audit_logs(tenant_id, created_at DESC);

CREATE TABLE outbox_events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    event_type VARCHAR(60) NOT NULL CHECK (event_type ~ '^[A-Z][A-Z0-9_]{2,59}$'),
    payload JSONB NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'DELIVERED', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 10 CHECK (max_attempts > 0),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_error VARCHAR(500),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    delivered_at TIMESTAMPTZ,
    pii_erased_at TIMESTAMPTZ,

    CONSTRAINT ck_outbox_delivered_time
        CHECK ((status = 'DELIVERED') = (delivered_at IS NOT NULL)),
    CONSTRAINT ck_outbox_erased_state
        CHECK (pii_erased_at IS NULL OR payload = '{}'::jsonb)
);
COMMENT ON TABLE outbox_events IS 'SC-013, FR-17, outbox-relay design. Written in the same transaction as the business change, delivered at least once. WALLET_CREDIT events drive credit_wallet.lua (ADR-005).';
CREATE INDEX idx_outbox_pending ON outbox_events(next_attempt_at) WHERE status = 'PENDING';
CREATE INDEX idx_outbox_tenant_type ON outbox_events(tenant_id, event_type, status);

CREATE TABLE webhook_deliveries (
    delivery_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    webhook_endpoint_id UUID NOT NULL,
    event_id UUID NOT NULL REFERENCES outbox_events(event_id) ON DELETE RESTRICT,
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    -- Unix seconds sent in X-Arohha-Timestamp (SC-085).
    signature_timestamp BIGINT NOT NULL,
    response_status INTEGER,
    latency_ms INTEGER CHECK (latency_ms >= 0),
    error VARCHAR(500),
    delivered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (webhook_endpoint_id, event_id, attempt),
    CONSTRAINT fk_deliveries_endpoint
        FOREIGN KEY (tenant_id, webhook_endpoint_id) REFERENCES webhook_endpoints(tenant_id, webhook_endpoint_id) ON DELETE RESTRICT
);
COMMENT ON TABLE webhook_deliveries IS 'SC-012, Doc 09 P07 tab 2. One row per signed delivery attempt. Holds no payload: outbox_events does.';
CREATE INDEX idx_webhook_deliveries_endpoint ON webhook_deliveries(webhook_endpoint_id, created_at DESC);

-- =============================================================================
-- 8. Row-level security (SC-014, ADR-006)
-- =============================================================================
--
-- Policy expression: NULLIF(current_setting('app.current_tenant_id', true), '')::uuid.
-- An unset or empty tenant makes the comparison NULL, so it returns no rows and no write
-- passes. A malformed value raises an error at the cast, which also returns nothing.
--
-- FORCE means the table owner is subject to these policies too. arohha_owner has no policy
-- and therefore sees nothing, except one read-only policy on api_keys for its
-- SECURITY DEFINER lookup function.
--
-- arohha_platform is the settler, reconciler, relay and admin plane. It works across
-- tenants, so its policies do not filter. Its reach is limited by the table and column
-- GRANTs in the next section.

DO $tenant_owned$
DECLARE
    table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'users_rbac',
        'tenant_phoneme_lexicons',
        'prosody_finetune_dataset',
        'tenant_fact_graphs',
        'call_sessions',
        'needs_you_escalations',
        'billing_accounts',
        'ledger_journal_entries',
        'call_cogs_audit',
        'dpdp_consent_audit_ledger',
        'enterprise_mcp_tools',
        'api_keys',
        'webhook_endpoints',
        'webhook_deliveries',
        'campaigns',
        'campaign_leads',
        'integrations',
        'whatsapp_messages',
        'payments',
        'idempotency_keys',
        'uploads',
        'audit_logs',
        'data_principal_keys',
        'dpdp_erasure_requests',
        'loopback_verifications',
        'recipient_preferences',
        'gst_invoices',
        'outbox_events',
        'mcp_tool_invocations'
    ] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format(
            $sql$CREATE POLICY tenant_isolation ON %I
                 AS PERMISSIVE FOR ALL TO arohha_app
                 USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                 WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)$sql$,
            table_name
        );
        EXECUTE format(
            $sql$CREATE POLICY platform_all_tenants ON %I
                 AS PERMISSIVE FOR ALL TO arohha_platform
                 USING (true)
                 WITH CHECK (true)$sql$,
            table_name
        );
    END LOOP;
END
$tenant_owned$;

-- tenants: arohha_app can read and update only its own row and cannot add or remove any.
-- Creating a tenant (signup) and every status change happen through arohha_platform.
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenants
    AS PERMISSIVE FOR ALL TO arohha_app
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
CREATE POLICY platform_all_tenants ON tenants
    AS PERMISSIVE FOR ALL TO arohha_platform
    USING (true)
    WITH CHECK (true);

-- telecom_number_inventory: a tenant sees only numbers assigned to it, and only the
-- non-commercial columns (see the column GRANTs). Unassigned stock and all writes
-- belong to arohha_platform, which runs the inventory (Doc 09 A03) and number allocation.
ALTER TABLE telecom_number_inventory ENABLE ROW LEVEL SECURITY;
ALTER TABLE telecom_number_inventory FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_assigned_numbers ON telecom_number_inventory
    AS PERMISSIVE FOR SELECT TO arohha_app
    USING (assigned_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
CREATE POLICY platform_all_numbers ON telecom_number_inventory
    AS PERMISSIVE FOR ALL TO arohha_platform
    USING (true)
    WITH CHECK (true);

-- voice_model_registry: global, no tenant_id. A tenant session (tenant set) can read
-- only customer-visible stages, CANARY_15 and PRODUCTION_GA (Doc 11 section 4). INTERNAL_LAB,
-- SHADOW_EVAL_5 and DEPRECATED rows are visible only to arohha_platform, which also writes
-- the registry (Doc 09 A06). With no tenant set, arohha_app sees no rows.
ALTER TABLE voice_model_registry ENABLE ROW LEVEL SECURITY;
ALTER TABLE voice_model_registry FORCE ROW LEVEL SECURITY;
CREATE POLICY customer_visible_models ON voice_model_registry
    AS PERMISSIVE FOR SELECT TO arohha_app
    USING (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND release_stage IN ('CANARY_15', 'PRODUCTION_GA')
    );
CREATE POLICY platform_all_models ON voice_model_registry
    AS PERMISSIVE FOR ALL TO arohha_platform
    USING (true)
    WITH CHECK (true);

-- api_keys: the lookup function below runs as arohha_owner and needs to read this one table.
CREATE POLICY owner_key_lookup ON api_keys
    AS PERMISSIVE FOR SELECT TO arohha_owner
    USING (true);

-- A request's API key has to be matched to a tenant before a tenant can be set. This is the
-- only cross-tenant read arohha_app has: exact-hash lookup, active keys only.
CREATE FUNCTION arohha_resolve_api_key(p_key_hash TEXT)
RETURNS TABLE (tenant_id UUID, key_id UUID, scopes TEXT[])
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT k.tenant_id, k.key_id, k.scopes
    FROM public.api_keys AS k
    WHERE k.key_hash = p_key_hash
      AND k.revoked_at IS NULL
      AND (k.expires_at IS NULL OR k.expires_at > now());
$$;
REVOKE ALL ON FUNCTION arohha_resolve_api_key(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION arohha_resolve_api_key(TEXT) TO arohha_app;

-- =============================================================================
-- 9. Grants: every table is granted explicitly, narrowest that works (brief P0-B2)
-- =============================================================================

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO arohha_app, arohha_platform;

-- tenants
GRANT SELECT ON tenants TO arohha_app;
GRANT UPDATE (spoken_brand_name, industry_vertical, fallback_human_e164, carrier_operator,
              forwarding_setup_method, active_voice_model_id, prosody_config) ON tenants TO arohha_app;
GRANT SELECT, INSERT ON tenants TO arohha_platform;
GRANT UPDATE (legal_business_name, surface_tier, owner_mobile_e164, fallback_human_e164,
              carrier_operator, forwarding_setup_method, forwarding_verified, forwarding_verified_at,
              active_voice_model_id, dlt_entity_id, dlt_telemarketer_chain_id, a2p_declaration_ref,
              kyc_status, account_status, offboarded_at, pii_erased_at) ON tenants TO arohha_platform;

-- users_rbac
GRANT SELECT, INSERT ON users_rbac TO arohha_app;
GRANT UPDATE (email, phone_e164, full_name, role, last_login_at, pii_erased_at) ON users_rbac TO arohha_app;
GRANT SELECT, INSERT ON users_rbac TO arohha_platform;
GRANT UPDATE (email, phone_e164, full_name, role, last_login_at, pii_erased_at) ON users_rbac TO arohha_platform;

-- voice_model_registry: runtime reads visible stages, the admin plane manages the release gate.
GRANT SELECT ON voice_model_registry TO arohha_app;
GRANT SELECT, INSERT, UPDATE ON voice_model_registry TO arohha_platform;

-- tenant_phoneme_lexicons: tenant-managed, including removal. A tenant edits the pronunciation,
-- never the row's identity or which tenant owns it.
GRANT SELECT, INSERT, DELETE ON tenant_phoneme_lexicons TO arohha_app;
GRANT UPDATE (raw_word_or_phrase, language_code, ipa_or_phonetic_override, is_active)
    ON tenant_phoneme_lexicons TO arohha_app;
GRANT SELECT ON tenant_phoneme_lexicons TO arohha_platform;

-- prosody_finetune_dataset and call_cogs_audit: internal, arohha_app has no access.
GRANT SELECT, INSERT, UPDATE ON prosody_finetune_dataset TO arohha_platform;
GRANT SELECT, INSERT ON call_cogs_audit TO arohha_platform;

-- tenant_fact_graphs
GRANT SELECT, INSERT ON tenant_fact_graphs TO arohha_app;
GRANT UPDATE (status, canonical_json, compiled_prompt_prefix, gemini_cache_name, cache_expires_at,
              llm_cache_status, entity_price_map, policy_claim_map, hours_map, fact_map, item_lexicon,
              strict_bargaining_policy, max_discount_pct) ON tenant_fact_graphs TO arohha_app;
GRANT SELECT ON tenant_fact_graphs TO arohha_platform;
GRANT UPDATE (gemini_cache_name, cache_expires_at, llm_cache_status) ON tenant_fact_graphs TO arohha_platform;

-- telecom_number_inventory: tenants see safe columns only; commercial details stay internal.
GRANT SELECT (number_id, e164_number, number_type, telecom_circle, assigned_tenant_id, status)
    ON telecom_number_inventory TO arohha_app;
GRANT SELECT, INSERT, UPDATE ON telecom_number_inventory TO arohha_platform;

-- uploads
GRANT SELECT, INSERT ON uploads TO arohha_app;
GRANT UPDATE (status, s3_uri, source_url, original_file_name, pii_erased_at) ON uploads TO arohha_app;
GRANT SELECT ON uploads TO arohha_platform;
GRANT UPDATE (status, s3_uri, source_url, original_file_name, pii_erased_at) ON uploads TO arohha_platform;

-- campaigns and campaign_leads
GRANT SELECT, INSERT ON campaigns TO arohha_app;
GRANT UPDATE (name, call_category, trai_route, a2p_declaration_ref, fact_graph_id, status, scheduled_at)
    ON campaigns TO arohha_app;
GRANT SELECT ON campaigns TO arohha_platform;
GRANT UPDATE (status) ON campaigns TO arohha_platform;

GRANT SELECT, INSERT ON campaign_leads TO arohha_app;
GRANT UPDATE (status, attempts, call_id, phone_e164, customer_name, dynamic_session_facts, pii_erased_at)
    ON campaign_leads TO arohha_app;
GRANT SELECT ON campaign_leads TO arohha_platform;
GRANT UPDATE (status, attempts, call_id, phone_e164, customer_name, dynamic_session_facts, pii_erased_at)
    ON campaign_leads TO arohha_platform;

-- call_sessions: the runtime role cannot touch money columns (billed_pulses, charged_amount_paise,
-- settled_at, settled_by, billing_flag, carrier_answered_seconds) on INSERT or UPDATE; only the
-- settler can (SC-270). started_at is written only by the column default, so a worker's clock never
-- reaches it (SC-266). pii_erased_at comes only from the erasure workflow, never a new row.
-- pulse_cost_paise is the settler's: the runtime role cannot choose a call's price (SC-285).
GRANT SELECT ON call_sessions TO arohha_app;
GRANT INSERT (call_id, tenant_id, fact_graph_id, voice_model_id, campaign_id, direction, caller_e164,
              did_or_trunk_e164, sip_diversion_e164, trai_series_route, a2p_declaration_ref, call_status,
              duration_seconds, reserved_pulses, last_billing_sync_at, detected_languages,
              p50_turn_latency_ms, p95_turn_latency_ms, barge_in_count, zero_guess_intercepts,
              live_mos_estimate, structured_extraction, transcript_redacted, recording_s3_uri,
              whatsapp_summary_sent, dynamic_session_facts, dynamic_fact_types, call_objective,
              structured_output_schema, missed_call_whatsapp_bridge, webhook_url, from_channel_type,
              language_preference, regional_hint, scheduled_at, ended_at)
    ON call_sessions TO arohha_app;
GRANT UPDATE (caller_e164, sip_diversion_e164, call_status, duration_seconds, reserved_pulses,
              last_billing_sync_at, detected_languages, p50_turn_latency_ms,
              p95_turn_latency_ms, barge_in_count, zero_guess_intercepts, live_mos_estimate,
              structured_extraction, transcript_redacted, recording_s3_uri, whatsapp_summary_sent,
              dynamic_session_facts, dynamic_fact_types, ended_at, pii_erased_at)
    ON call_sessions TO arohha_app;
GRANT SELECT ON call_sessions TO arohha_platform;
GRANT UPDATE (call_status, duration_seconds, reserved_pulses, last_billing_sync_at, pulse_cost_paise,
              billed_pulses, charged_amount_paise, settled_at, settled_by, billing_flag,
              carrier_answered_seconds, whatsapp_summary_sent, caller_e164, sip_diversion_e164,
              recording_s3_uri, transcript_redacted, structured_extraction, dynamic_session_facts,
              ended_at, pii_erased_at)
    ON call_sessions TO arohha_platform;

-- needs_you_escalations
GRANT SELECT, INSERT ON needs_you_escalations TO arohha_app;
GRANT UPDATE (status, owner_response_text, promoted_to_fact_graph, resolved_at, caller_phone,
              unverified_question_transcript, unverified_question_summary, pii_erased_at)
    ON needs_you_escalations TO arohha_app;
GRANT SELECT ON needs_you_escalations TO arohha_platform;
GRANT UPDATE (status, resolved_at, caller_phone, unverified_question_transcript,
              unverified_question_summary, pii_erased_at)
    ON needs_you_escalations TO arohha_platform;

-- billing_accounts: tenants set preferences only. The rate, mode, credit limit and balance belong
-- to the platform.
GRANT SELECT ON billing_accounts TO arohha_app;
GRANT UPDATE (auto_recharge_enabled, auto_recharge_threshold_paise, auto_recharge_amount_paise, gstin)
    ON billing_accounts TO arohha_app;
GRANT SELECT, INSERT ON billing_accounts TO arohha_platform;
GRANT UPDATE (billing_mode, rate_per_minute_paise, credit_limit_paise, wallet_balance_paise,
              razorpay_mandate_id) ON billing_accounts TO arohha_platform;

-- ledger_journal_entries: nobody updates or deletes. Only the settler and top-up path insert.
GRANT SELECT ON ledger_journal_entries TO arohha_app;
GRANT SELECT, INSERT ON ledger_journal_entries TO arohha_platform;

-- payments and gst_invoices: written by the billing back office.
GRANT SELECT ON payments TO arohha_app;
GRANT SELECT, INSERT ON payments TO arohha_platform;
GRANT UPDATE (status, provider_payment_id, captured_at) ON payments TO arohha_platform;
GRANT SELECT ON gst_invoices TO arohha_app;
GRANT SELECT, INSERT ON gst_invoices TO arohha_platform;
GRANT UPDATE (status, document_s3_uri, issued_at) ON gst_invoices TO arohha_platform;

-- data_principal_keys: created during a call, destroyed only through the erasure workflow.
GRANT SELECT, INSERT ON data_principal_keys TO arohha_app;
GRANT UPDATE (last_processing_at) ON data_principal_keys TO arohha_app;
GRANT SELECT ON data_principal_keys TO arohha_platform;
GRANT UPDATE (wrapped_key, phone_lookup_hash, status, last_processing_at, destroyed_at, destroyed_reason)
    ON data_principal_keys TO arohha_platform;

-- dpdp_consent_audit_ledger: append-only for everyone.
GRANT SELECT, INSERT ON dpdp_consent_audit_ledger TO arohha_app;
GRANT SELECT, INSERT ON dpdp_consent_audit_ledger TO arohha_platform;

-- dpdp_erasure_requests: the tenant only raises a request (ADR-007 section 6). The status and every
-- later step belong to the erasure worker, so a new row can only start as RECEIVED (SC-270).
GRANT SELECT ON dpdp_erasure_requests TO arohha_app;
GRANT INSERT (request_id, tenant_id, data_principal_key_id, request_source, requested_at)
    ON dpdp_erasure_requests TO arohha_app;
GRANT SELECT ON dpdp_erasure_requests TO arohha_platform;
-- The worker holds the status column, so trg_erasure_verified_guard is what limits VERIFIED (SC-268).
GRANT UPDATE (status, restricted_at, destroy_at, destroyed_at, verified_at, legal_hold_citation,
              handled_by, rejection_reason)
    ON dpdp_erasure_requests TO arohha_platform;

-- loopback_verifications
GRANT SELECT, INSERT ON loopback_verifications TO arohha_app;
GRANT UPDATE (status, diversion_header_present, history_info_present, parsed_forwarded_e164, parsed_reason,
              redis_lookup_latency_us, assigned_number_id, completed_at, owner_e164, pii_erased_at)
    ON loopback_verifications TO arohha_app;
GRANT SELECT ON loopback_verifications TO arohha_platform;
GRANT UPDATE (status, diversion_header_present, history_info_present, parsed_forwarded_e164, parsed_reason,
              redis_lookup_latency_us, assigned_number_id, completed_at, owner_e164, pii_erased_at)
    ON loopback_verifications TO arohha_platform;

-- recipient_preferences: the gate and tenant staff read and record these. The hash of a live row
-- never changes, and only the erasure workflow may clear it.
GRANT SELECT, INSERT ON recipient_preferences TO arohha_app;
GRANT UPDATE (promotional_bands_on, promotional_opt_out, promotional_opted_out_at, service_opt_out,
              service_opted_out_at, whatsapp_opt_out, whatsapp_opted_out_at, consent_source,
              consent_reference, consent_recorded_at, consent_expires_at)
    ON recipient_preferences TO arohha_app;
GRANT SELECT ON recipient_preferences TO arohha_platform;
GRANT UPDATE (phone_lookup_hash, pii_erased_at) ON recipient_preferences TO arohha_platform;

-- enterprise_mcp_tools and mcp_tool_invocations
GRANT SELECT, INSERT ON enterprise_mcp_tools TO arohha_app;
GRANT UPDATE (description, transport, endpoint_url, hmac_secret_encrypted, timeout_ms,
              acoustic_filler_threshold_ms, safe_to_prefetch, parameters_schema, response_mapping, is_active)
    ON enterprise_mcp_tools TO arohha_app;
GRANT SELECT ON enterprise_mcp_tools TO arohha_platform;
GRANT SELECT, INSERT ON mcp_tool_invocations TO arohha_app;
GRANT SELECT ON mcp_tool_invocations TO arohha_platform;
-- Only the erasure workflow writes here, and only the erased state, one way (SC-270). The column
-- grant limits which columns; trg_invocation_erasure_only and ck_invocations_erased_state limit the values.
GRANT UPDATE (request_redacted, response_mapped, pii_erased_at) ON mcp_tool_invocations TO arohha_platform;

-- api_keys: tenants never read a key hash. The platform can read for support.
GRANT SELECT (key_id, tenant_id, name, key_prefix, scopes, last_used_at, expires_at, revoked_at, created_by, created_at)
    ON api_keys TO arohha_app;
GRANT INSERT ON api_keys TO arohha_app;
GRANT UPDATE (name, last_used_at, revoked_at) ON api_keys TO arohha_app;
GRANT SELECT ON api_keys TO arohha_platform;
GRANT UPDATE (revoked_at) ON api_keys TO arohha_platform;

-- webhook_endpoints: the signing secret is readable only by the relay.
GRANT SELECT (webhook_endpoint_id, tenant_id, url, events, is_active, created_at, disabled_at)
    ON webhook_endpoints TO arohha_app;
GRANT INSERT ON webhook_endpoints TO arohha_app;
GRANT UPDATE (url, events, is_active, disabled_at) ON webhook_endpoints TO arohha_app;
GRANT SELECT ON webhook_endpoints TO arohha_platform;
GRANT UPDATE (is_active, disabled_at) ON webhook_endpoints TO arohha_platform;

-- webhook_deliveries: written by the relay, inspected by tenants.
GRANT SELECT ON webhook_deliveries TO arohha_app;
GRANT SELECT, INSERT ON webhook_deliveries TO arohha_platform;
GRANT UPDATE (response_status, latency_ms, error, delivered_at) ON webhook_deliveries TO arohha_platform;

-- integrations: credentials stay out of tenant reads.
GRANT SELECT (integration_id, tenant_id, provider, status, config, created_at, updated_at)
    ON integrations TO arohha_app;
GRANT INSERT ON integrations TO arohha_app;
GRANT UPDATE (status, config, credentials_encrypted) ON integrations TO arohha_app;
GRANT SELECT ON integrations TO arohha_platform;

-- whatsapp_messages
GRANT SELECT, INSERT ON whatsapp_messages TO arohha_app;
GRANT UPDATE (status, provider_message_id, peer_e164, payload, pii_erased_at) ON whatsapp_messages TO arohha_app;
GRANT SELECT, INSERT ON whatsapp_messages TO arohha_platform;
GRANT UPDATE (status, provider_message_id, peer_e164, payload, pii_erased_at) ON whatsapp_messages TO arohha_platform;

-- idempotency_keys
GRANT SELECT, INSERT ON idempotency_keys TO arohha_app;
GRANT UPDATE (status, response_code, response_body) ON idempotency_keys TO arohha_app;
GRANT SELECT, DELETE ON idempotency_keys TO arohha_platform;

-- audit_logs: add and read only.
GRANT SELECT, INSERT ON audit_logs TO arohha_app;
GRANT SELECT, INSERT ON audit_logs TO arohha_platform;

-- outbox_events
GRANT SELECT, INSERT ON outbox_events TO arohha_app;
GRANT SELECT, INSERT ON outbox_events TO arohha_platform;
GRANT UPDATE (status, attempts, next_attempt_at, last_error, delivered_at, payload, pii_erased_at)
    ON outbox_events TO arohha_platform;

COMMIT;
