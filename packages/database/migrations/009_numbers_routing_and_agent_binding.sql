-- =====================================================================
-- 009_numbers_routing_and_agent_binding.sql
--
-- Phase 6: Self-serve telephony, agent-to-number routing, and quick test targeting.
-- 1. Bind inbound DIDs/VMNs/BYOC numbers to a specific tenant AI agent (`assigned_agent_id`).
-- 2. Bind tenant DoT call-forwarding path to a specific AI agent (`forwarding_agent_id`).
-- 3. Allow individual leads / quick test calls (`campaign_leads.agent_id`) to target a specific agent.
-- 4. Seed default shared ingress + regional city DID / VMN pool inventory (idempotent).
--
-- Apply once as arohha_owner, after 008:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 009_numbers_routing_and_agent_binding.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

-- 1. Agent binding on telecom_number_inventory
ALTER TABLE telecom_number_inventory
    ADD COLUMN IF NOT EXISTS assigned_agent_id UUID REFERENCES tenant_agents(agent_id) ON DELETE SET NULL;

GRANT SELECT (assigned_agent_id) ON telecom_number_inventory TO arohha_app;
GRANT UPDATE (assigned_agent_id) ON telecom_number_inventory TO arohha_app;

-- 2. Agent binding on tenants call-forwarding configuration
ALTER TABLE tenants
    ADD COLUMN IF NOT EXISTS forwarding_agent_id UUID REFERENCES tenant_agents(agent_id) ON DELETE SET NULL;

GRANT UPDATE (forwarding_agent_id) ON tenants TO arohha_app, arohha_platform;

-- 3. Per-lead agent selection (used by Quick Test Call and webhook overrides)
ALTER TABLE campaign_leads
    ADD COLUMN IF NOT EXISTS agent_id UUID REFERENCES tenant_agents(agent_id) ON DELETE SET NULL;

GRANT INSERT (agent_id), UPDATE (agent_id) ON campaign_leads TO arohha_app, arohha_platform;

-- 4. Seed unassigned shared ingress + regional city DID / VMN pool stock
INSERT INTO telecom_number_inventory (
    e164_number, number_type, telecom_circle, provider, sip_trunk_uri,
    max_concurrent_channels, monthly_rental_cost_paise, assigned_tenant_id, status
) VALUES
    ('+914047362900', 'SHARED_INGRESS_DID', 'Telangana', 'PLIVO', 'sip:plivo-mum', 240, 0, NULL, 'ACTIVE'),
    ('+914048501101', 'DEDICATED_CITY_DID', 'Telangana (Hyderabad 040)', 'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
    ('+918048502202', 'DEDICATED_CITY_DID', 'Karnataka (Bengaluru 080)', 'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
    ('+912248503303', 'DEDICATED_CITY_DID', 'Maharashtra (Mumbai 022)', 'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
    ('+911148504404', 'DEDICATED_CITY_DID', 'Delhi NCR (011)', 'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
    ('+919849099101', 'DEDICATED_MOBILE_VMN', 'Pan-India Virtual Mobile', 'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE')
ON CONFLICT (e164_number) DO NOTHING;

COMMIT;
