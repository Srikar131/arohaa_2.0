-- =====================================================================
-- 003_lead_intake.sql
-- Leads that arrive one at a time and are called within 30 seconds (FR-47).
--
-- Apply once as arohha_owner, after 002:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 003_lead_intake.sql
--
-- A business's leads (from its website, ads, a CRM) land in one always-on campaign per tenant,
-- its lead inbox. The voice worker picks up each lead whose next attempt is due and calls it.
-- =====================================================================

BEGIN;

-- The lead inbox: at most one per tenant.
ALTER TABLE campaigns ADD COLUMN is_lead_inbox BOOLEAN NOT NULL DEFAULT FALSE;
CREATE UNIQUE INDEX uq_campaigns_one_lead_inbox ON campaigns(tenant_id) WHERE is_lead_inbox;

-- Where the lead came from (a short label the sender chooses, never personal data), and when it
-- was last called and is next due. A new lead is due at once.
ALTER TABLE campaign_leads
    ADD COLUMN source VARCHAR(40),
    ADD COLUMN last_attempt_at TIMESTAMPTZ,
    ADD COLUMN next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
-- The worker's poll: leads waiting to be called, oldest due first.
CREATE INDEX idx_campaign_leads_due ON campaign_leads(next_attempt_at) WHERE status = 'PENDING';

-- The gateway (runtime role) queues a lead again when the same person enquires again. The worker
-- (platform role) records each attempt. Inserts already cover every column.
GRANT UPDATE (source, next_attempt_at) ON campaign_leads TO arohha_app;
GRANT UPDATE (last_attempt_at, next_attempt_at) ON campaign_leads TO arohha_platform;

COMMIT;
