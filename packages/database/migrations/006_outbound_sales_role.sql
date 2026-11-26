-- =====================================================================
-- 006_outbound_sales_role.sql
--
-- Adds OUTBOUND_SALES to the allowed tenant_agents.role values so
-- businesses can deploy outbound sales / bulk calling agents cleanly.
--
-- Apply once as arohha_owner, after 005:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 006_outbound_sales_role.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

DO $alter_role$
DECLARE
    cname TEXT;
BEGIN
    SELECT conname INTO cname
    FROM pg_constraint
    WHERE conrelid = 'tenant_agents'::regclass
      AND contype = 'c'
      AND pg_get_constraintdef(oid) LIKE '%SPEED_TO_LEAD%'
    LIMIT 1;
    IF cname IS NOT NULL THEN
        EXECUTE format('ALTER TABLE tenant_agents DROP CONSTRAINT %I', cname);
    END IF;
END
$alter_role$;

ALTER TABLE tenant_agents
    ADD CONSTRAINT tenant_agents_role_check CHECK (role IN (
        'OUTBOUND_SALES', 'SPEED_TO_LEAD', 'INBOUND_RECEPTIONIST', 'FOLLOW_UP',
        'APPOINTMENT_REMINDER', 'FEEDBACK_RECOVERY', 'CUSTOM'
    ));

COMMIT;
