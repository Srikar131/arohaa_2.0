-- =====================================================================
-- 011_calling_window_default_trai.sql
--
-- A campaign that does not say otherwise dials only between 09:00 and
-- 21:00 India time. Migration 007 made 24/7 the default, so every lead
-- inbox, which is created without naming a window, was dialing at any
-- hour. 24/7 stays available, but only as a choice made on a campaign.
--
-- Existing lead inboxes move to the 09:00-21:00 window. Other campaigns
-- keep the window they were created with.
--
-- Apply once as arohha_owner, after 010:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 011_calling_window_default_trai.sql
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
    ALTER COLUMN calling_window SET DEFAULT 'TRAI_09_21_IST';

UPDATE campaigns
SET calling_window = 'TRAI_09_21_IST'
WHERE is_lead_inbox
  AND calling_window = 'ANYTIME_24X7';

COMMIT;
