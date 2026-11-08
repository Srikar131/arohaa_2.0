# DOCUMENT 10: Master Database ERD, Unified PostgreSQL DDL, Redis Keyspace & S3 Storage Architecture
**Component:** Multi-Tenant Data Layer, PostgreSQL 16 Schema, Row-Level Security (RLS), Redis 7.2 Real-Time State, S3 Audio Vault  
**Primary Region:** AWS Mumbai (`ap-south-1` Strictly Pinned)  
**Accounting & Verification Standards:** Whole-Paise Integer Billing (`600 paise/min` = `300 paise / 30s pulse`) + Entity-Bound `entity_price_map` & `policy_claim_map`  

---

## 1. High-Level Storage Topology (100% India-Pinned Polyglot Persistence)

| Storage Engine | Instance Tier (Mumbai `ap-south-1`) | Latency Target | Primary Responsibility |
| :--- | :--- | :--- | :--- |
| **1. Redis 7.2 Cluster** | AWS ElastiCache `cache.r7g.large` (Multi-AZ) | $< 1.2\text{ ms}$ | SIP Diversion $\rightarrow$ Tenant lookup, active call state, real-time $30\text{s}$ (`300 paise`) pulse credit reservation, India-sovereign circuit-breaker flags. |
| **2. PostgreSQL 16** | AWS RDS Multi-AZ `db.r7g.large` | $< 6.0\text{ ms}$ | System of record for Tenants, RBAC, Entity-Bound Fact-Graphs, Whole-Paise Ledger, Call Logs, DPDP Consent Chain, and Voice R&D Models. |
| **3. AWS S3 + KMS** | `ap-south-1` Standard $\rightarrow$ Glacier Instant Retrieval | Async / Streaming | Dual-channel $8\text{ kHz}/24\text{ kHz}$ call recordings, uploaded brochures/PDFs, Open-Weight LoRA weights, and 4-second audio slices. |

---

## 2. Complete Unified PostgreSQL 16 DDL (`001_init_arohha_schema.sql`)

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "btree_gist";

-- ============================================================================
-- 1. CORE TENANTS, USERS & SECURITY (MULTI-TENANT FOUNDATION)
-- ============================================================================
CREATE TABLE tenants (
    tenant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(80) UNIQUE NOT NULL,
    legal_business_name VARCHAR(200) NOT NULL,
    spoken_brand_name VARCHAR(120) NOT NULL,
    surface_tier VARCHAR(20) NOT NULL DEFAULT 'SURFACE_A_SMB' 
        CHECK (surface_tier IN ('SURFACE_A_SMB', 'SURFACE_B_MIDMARKET', 'SURFACE_C_ENTERPRISE')),
    industry_vertical VARCHAR(50) NOT NULL,
    
    -- Primary Owner & DoT-Compliant Forwarding Setup
    owner_mobile_e164 VARCHAR(20) UNIQUE NOT NULL,
    fallback_human_e164 VARCHAR(20) NOT NULL,
    carrier_operator VARCHAR(20) DEFAULT 'JIO' CHECK (carrier_operator IN ('JIO', 'AIRTEL', 'VI', 'BSNL', 'SIP_BYOT')),
    forwarding_setup_method VARCHAR(30) DEFAULT 'NATIVE_OS_SETTINGS'
        CHECK (forwarding_setup_method IN ('NATIVE_OS_SETTINGS', 'CARRIER_APP', 'DEDICATED_DID', 'LEGACY_USSD', 'SIP_BYOT')),
    forwarding_verified BOOLEAN NOT NULL DEFAULT FALSE,
    forwarding_verified_at TIMESTAMPTZ,
    
    -- Active Voice & Acoustic Prosody Configuration
    active_voice_model_id VARCHAR(64) NOT NULL DEFAULT 'vm_ananya_v4',
    prosody_config JSONB NOT NULL DEFAULT '{
        "speed": 1.04,
        "warmth_pitch": 78,
        "code_switch_ratio": 65,
        "backchannel_enabled": true,
        "breathing_pauses": true
    }',
    
    dlt_entity_id VARCHAR(64),
    dlt_telemarketer_chain_id VARCHAR(64),
    kyc_status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (kyc_status IN ('PENDING', 'VERIFIED', 'SUSPENDED')),
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_tenants_owner_mobile ON tenants(owner_mobile_e164);

CREATE TABLE users_rbac (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    email VARCHAR(255) UNIQUE,
    phone_e164 VARCHAR(20) UNIQUE NOT NULL,
    full_name VARCHAR(120) NOT NULL,
    role VARCHAR(30) NOT NULL CHECK (role IN (
        'TENANT_OWNER', 'TENANT_OPERATOR', 'TENANT_DEVELOPER',
        'SUPERADMIN_SRE', 'SUPERADMIN_VOICE_RD', 'SUPERADMIN_COMPLIANCE'
    )),
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 2. VOICE MODEL REGISTRY, PHONEME LEXICON & FINE-TUNING STUDIO (ADMIN A06/A07)
-- ============================================================================
CREATE TABLE voice_model_registry (
    model_id VARCHAR(64) PRIMARY KEY,
    display_name VARCHAR(150) NOT NULL,
    base_provider VARCHAR(50) NOT NULL, -- 'SARVAM_BULBUL_API', 'ORPHEUS_INDIC_3B_OPEN', 'INDIC_PARLER_OPEN', 'CARTESIA_API'
    model_training_mode VARCHAR(35) NOT NULL DEFAULT 'LEXICON_AND_PROSODY_ADAPTER'
        CHECK (model_training_mode IN ('LEXICON_AND_PROSODY_ADAPTER', 'OPEN_WEIGHT_LORA')),
    lora_checkpoint_s3_uri TEXT, -- Populated for OPEN_WEIGHT_LORA models hosted on AWS Mumbai g6e.2xlarge
    supported_languages TEXT[] NOT NULL,
    
    mos_overall NUMERIC(3, 2) NOT NULL DEFAULT 4.50,
    mos_code_switch NUMERIC(3, 2) NOT NULL DEFAULT 4.50,
    mos_8khz_cellular NUMERIC(3, 2) NOT NULL DEFAULT 4.50,
    p50_ttfb_ms INTEGER NOT NULL DEFAULT 135,
    caller_repeat_ask_rate_pct NUMERIC(4, 2) NOT NULL DEFAULT 1.50,
    caller_hangup_under_5s_pct NUMERIC(4, 2) NOT NULL DEFAULT 2.00,
    
    release_stage VARCHAR(30) NOT NULL DEFAULT 'INTERNAL_LAB' 
        CHECK (release_stage IN ('INTERNAL_LAB', 'SHADOW_EVAL_5', 'CANARY_15', 'PRODUCTION_GA', 'DEPRECATED')),
    sample_utterance TEXT NOT NULL,
    promoted_by UUID REFERENCES users_rbac(user_id),
    promoted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tenant_phoneme_lexicons (
    lexicon_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    raw_word_or_phrase VARCHAR(120) NOT NULL,
    language_code VARCHAR(20) NOT NULL DEFAULT 'te-IN',
    ipa_or_phonetic_override VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_phoneme_tenant ON tenant_phoneme_lexicons(tenant_id, is_active);

CREATE TABLE prosody_finetune_dataset (
    sample_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_call_id UUID NOT NULL,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    language_pair VARCHAR(30) NOT NULL,
    issue_category VARCHAR(50) NOT NULL,
    
    original_ai_text TEXT NOT NULL,
    corrected_prosody_markup TEXT NOT NULL,
    audio_slice_s3_uri TEXT,
    
    training_status VARCHAR(30) NOT NULL DEFAULT 'QUEUED_FROM_LIVE_TAP'
        CHECK (training_status IN ('QUEUED_FROM_LIVE_TAP', 'VERIFIED_BY_LINGUIST', 'APPLIED_TO_LEXICON', 'TRAINED_IN_OPEN_LORA', 'REJECTED')),
    lora_run_id VARCHAR(64),
    flagged_by UUID REFERENCES users_rbac(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 3. ENTITY-BOUND CANONICAL FACT-GRAPH & "NEEDS YOU" FLYWHEEL (DOC 03)
-- ============================================================================
CREATE TABLE tenant_fact_graphs (
    fact_graph_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    status VARCHAR(25) NOT NULL CHECK (status IN ('DRAFT', 'PREFLIGHT_VERIFIED', 'ACTIVE', 'ARCHIVED')),
    
    canonical_json JSONB NOT NULL,
    compiled_prompt_prefix TEXT NOT NULL,
    gemini_cache_name VARCHAR(255),
    cache_expires_at TIMESTAMPTZ,
    
    -- Entity-Bound Price & Boolean Policy Maps (Replaces naive flat number lists)
    entity_price_map JSONB NOT NULL DEFAULT '{}',
    policy_claim_map JSONB NOT NULL DEFAULT '{}',
    strict_bargaining_policy VARCHAR(30) NOT NULL DEFAULT 'ZERO_DISCOUNT',
    
    created_by UUID REFERENCES users_rbac(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(tenant_id, version_number)
);

-- ============================================================================
-- 4. TELECOM INVENTORY & CALL SESSIONS (DOCS 02, 04, 07)
-- ============================================================================
CREATE TABLE telecom_number_inventory (
    number_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    e164_number VARCHAR(20) UNIQUE NOT NULL,
    number_type VARCHAR(30) NOT NULL CHECK (number_type IN (
        'SHARED_INGRESS_DID', 'DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN',
        'TRAI_1601_TRANSACTIONAL', 'TRAI_140_PROMOTIONAL'
    )),
    telecom_circle VARCHAR(30) NOT NULL,
    provider VARCHAR(30) NOT NULL,
    sip_trunk_uri VARCHAR(255) NOT NULL,
    max_concurrent_channels INTEGER NOT NULL DEFAULT 60,
    monthly_rental_cost_inr NUMERIC(10, 2) NOT NULL DEFAULT 0,
    assigned_tenant_id UUID REFERENCES tenants(tenant_id),
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE call_sessions (
    call_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    fact_graph_id UUID NOT NULL REFERENCES tenant_fact_graphs(fact_graph_id),
    voice_model_id VARCHAR(64) NOT NULL REFERENCES voice_model_registry(model_id),
    
    direction VARCHAR(12) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND', 'WEBRTC_SIM')),
    caller_e164 VARCHAR(20) NOT NULL,
    did_or_trunk_e164 VARCHAR(20) NOT NULL,
    sip_diversion_e164 VARCHAR(20),
    trai_series_route VARCHAR(25) NOT NULL,
    
    call_status VARCHAR(35) NOT NULL CHECK (call_status IN (
        'RINGING', 'IN_PROGRESS', 'COMPLETED_RESOLVED', 'ESCALATED_NEEDS_YOU',
        'MISSED_1601_WA_SENT', 'BYPASSED_TO_HUMAN', 'FAILED'
    )),
    
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    billed_pulses INTEGER NOT NULL DEFAULT 0,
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
    
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ
);

CREATE INDEX idx_calls_tenant_started ON call_sessions(tenant_id, started_at DESC);

CREATE TABLE needs_you_escalations (
    escalation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    call_id UUID NOT NULL REFERENCES call_sessions(call_id),
    caller_phone VARCHAR(20) NOT NULL,
    caller_language VARCHAR(20) NOT NULL,
    
    unverified_question_transcript TEXT NOT NULL,
    unverified_question_summary TEXT NOT NULL,
    intent_category VARCHAR(50) NOT NULL,
    
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING' 
        CHECK (status IN ('PENDING', 'OWNER_REPLIED', 'AUTO_CALLBACK_COMPLETED', 'CLOSED')),
    owner_response_text TEXT,
    promoted_to_fact_graph BOOLEAN NOT NULL DEFAULT FALSE,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

-- ============================================================================
-- 5. WHOLE-PAISE DOUBLE-ENTRY BILLING LEDGER & COGS AUDITOR (DOC 05)
-- ============================================================================
CREATE TABLE billing_accounts (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID UNIQUE NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    billing_mode VARCHAR(25) NOT NULL DEFAULT 'PREPAID_WALLET' 
        CHECK (billing_mode IN ('PREPAID_WALLET', 'POSTPAID_ENTERPRISE')),
    
    -- Strictly whole paise: 600 paise/min (₹6.00/min) = 300 paise per 30s pulse
    rate_per_minute_paise BIGINT NOT NULL DEFAULT 600 CHECK (rate_per_minute_paise % 2 = 0),
    pulse_duration_seconds INTEGER NOT NULL DEFAULT 30,
    pulse_cost_paise BIGINT GENERATED ALWAYS AS (rate_per_minute_paise / 2) STORED,
    
    wallet_balance_paise BIGINT NOT NULL DEFAULT 0,
    credit_limit_paise BIGINT NOT NULL DEFAULT 0,
    auto_recharge_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_recharge_threshold_paise BIGINT NOT NULL DEFAULT 12000,
    auto_recharge_amount_paise BIGINT NOT NULL DEFAULT 120000,
    gstin VARCHAR(20),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ledger_journal_entries (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    reference_type VARCHAR(35) NOT NULL,
    reference_id UUID NOT NULL,
    debit_account VARCHAR(50) NOT NULL,
    credit_account VARCHAR(50) NOT NULL,
    amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
    balance_after_paise BIGINT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE call_cogs_audit (
    call_id UUID PRIMARY KEY REFERENCES call_sessions(call_id),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    call_duration_seconds INTEGER NOT NULL,
    billed_pulses INTEGER NOT NULL,
    retail_revenue_paise BIGINT NOT NULL,
    
    telco_cost_subpaise BIGINT NOT NULL,
    asr_cost_subpaise BIGINT NOT NULL,
    llm_cost_subpaise BIGINT NOT NULL,
    tts_cost_subpaise BIGINT NOT NULL,
    infra_cost_subpaise BIGINT NOT NULL,
    whatsapp_cost_subpaise BIGINT NOT NULL,
    
    total_cogs_paise NUMERIC(12, 4) NOT NULL,
    gross_margin_percentage NUMERIC(5, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 6. DPDP ACT 2026 IMMUTABLE CONSENT LEDGER & ENTERPRISE MCP TOOLS (DOCS 06, 07)
-- ============================================================================
CREATE TABLE dpdp_consent_audit_ledger (
    consent_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    data_principal_phone_hash CHAR(64) NOT NULL,
    data_principal_phone_encrypted BYTEA NOT NULL,
    call_id UUID NOT NULL REFERENCES call_sessions(call_id),
    direction VARCHAR(12) NOT NULL,
    trai_series_used VARCHAR(25) NOT NULL,
    ai_disclosure_played BOOLEAN NOT NULL DEFAULT TRUE,
    disclosure_timestamp_ms INTEGER NOT NULL DEFAULT 0,
    consent_purpose VARCHAR(100) NOT NULL,
    consent_artifact_signature CHAR(64) NOT NULL,
    retention_expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '7 years'),
    erasure_requested_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE enterprise_mcp_tools (
    tool_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    tool_name VARCHAR(80) NOT NULL,
    description TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    hmac_secret_encrypted BYTEA NOT NULL,
    timeout_ms INTEGER NOT NULL DEFAULT 1500,
    filler_threshold_ms INTEGER NOT NULL DEFAULT 450,
    parameters_json_schema JSONB NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(tenant_id, tool_name)
);

-- ============================================================================
-- 7. ROW-LEVEL SECURITY (RLS) FOR ZERO-TRUST TENANT ISOLATION
-- ============================================================================
ALTER TABLE tenant_fact_graphs ENABLE ROW LEVEL SECURITY;
ALTER TABLE call_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE needs_you_escalations ENABLE ROW LEVEL SECURITY;
ALTER TABLE billing_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_journal_entries ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_policy ON call_sessions
    USING (tenant_id = current_setting('app.current_tenant_id', true)::UUID);
```