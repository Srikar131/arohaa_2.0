-- =====================================================================
-- 007_campaign_calling_window.sql
--
-- Lets each campaign choose between TRAI-recommended hours (09:00-21:00 IST)
-- and 24/7 dialing instead of a global worker lock. Existing lead-inbox
-- and active test campaigns default to ANYTIME_24X7.
--
-- Apply once as arohha_owner, after 006:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 007_campaign_calling_window.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

ALTER TABLE campaigns
    ADD COLUMN IF NOT EXISTS calling_window VARCHAR(20) NOT NULL DEFAULT 'ANYTIME_24X7'
        CHECK (calling_window IN ('TRAI_09_21_IST', 'ANYTIME_24X7'));

GRANT INSERT (calling_window), UPDATE (calling_window) ON campaigns TO arohha_app;
GRANT UPDATE (calling_window) ON campaigns TO arohha_platform;

COMMIT;
