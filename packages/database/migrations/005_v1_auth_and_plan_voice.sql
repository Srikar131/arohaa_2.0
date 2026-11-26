-- =====================================================================
-- 005_v1_auth_and_plan_voice.sql
--
-- v1 launch additions:
-- 1. Password authentication columns on users_rbac (readable/writable by
--    arohha_platform only; arohha_app cannot read password_hash).
-- 2. Global plan-level voice_profile on billing_plans so every business on
--    a commercial plan inherits the plan's voice, model, speed (pace), and
--    emotion/tone profile configured by Arohha staff.
--
-- Apply once as arohha_owner, after 004:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 005_v1_auth_and_plan_voice.sql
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
-- 1. User password authentication on users_rbac
-- ---------------------------------------------------------------------

ALTER TABLE users_rbac
    ADD COLUMN IF NOT EXISTS password_hash TEXT,
    ADD COLUMN IF NOT EXISTS password_updated_at TIMESTAMPTZ;

REVOKE SELECT ON users_rbac FROM arohha_app;
GRANT SELECT (user_id, tenant_id, email, phone_e164, full_name, role, last_login_at, pii_erased_at, created_at)
    ON users_rbac TO arohha_app;
GRANT UPDATE (email, phone_e164, full_name, role, last_login_at, pii_erased_at, password_hash, password_updated_at)
    ON users_rbac TO arohha_platform;

-- ---------------------------------------------------------------------
-- 2. Global plan-level voice, model, speed, and emotion profile
-- ---------------------------------------------------------------------

ALTER TABLE billing_plans
    ADD COLUMN IF NOT EXISTS voice_profile JSONB NOT NULL DEFAULT '{
        "tts_engine": "sarvam",
        "voices": {
            "te-IN": "kavitha_te_conversation",
            "hi-IN": "simran_hi_conversation",
            "en-IN": "simran_en_conversation"
        },
        "pace": 1.0,
        "emotion": "WARM_FRIENDLY",
        "llm_model": "gemini-3.5-flash",
        "asr_model": "saaras:v3-realtime",
        "asr_language": "auto",
        "silence_ms": 500,
        "barge_in": true
    }'::jsonb;

COMMENT ON COLUMN billing_plans.voice_profile IS
    'Global v1 voice, model, speed (pace), and emotion settings inherited by every tenant on this plan.';

UPDATE billing_plans
SET voice_profile = '{
    "tts_engine": "sarvam",
    "voices": {
        "te-IN": "kavitha_te_conversation",
        "hi-IN": "simran_hi_conversation",
        "en-IN": "simran_en_conversation"
    },
    "pace": 1.0,
    "emotion": "WARM_FRIENDLY",
    "llm_model": "gemini-3.5-flash",
    "asr_model": "saaras:v3-realtime",
    "asr_language": "auto",
    "silence_ms": 500,
    "barge_in": true
}'::jsonb
WHERE voice_profile = '{}'::jsonb
   OR NOT (voice_profile ? 'tts_engine');

COMMIT;
