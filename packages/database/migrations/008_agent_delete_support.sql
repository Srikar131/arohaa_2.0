-- =====================================================================
-- 008_agent_delete_support.sql
--
-- Enables safe hard-delete (for unused agents) and soft-delete (deleted_at)
-- for agents referenced by historical call_sessions or customer_memory.
--
-- Apply once as arohha_owner, after 007:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 008_agent_delete_support.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

ALTER TABLE tenant_agents
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

GRANT UPDATE (deleted_at) ON tenant_agents TO arohha_app;
GRANT DELETE ON tenant_agents TO arohha_app;
GRANT UPDATE (deleted_at), DELETE ON tenant_agents TO arohha_platform;

COMMIT;
