-- =====================================================================
-- 012_expand_crm_providers.sql
--
-- Expands integrations.provider CHECK constraint to support universal
-- speed-to-lead sources: GENERIC_WEBHOOK, GOOGLE_SHEETS, WEBSITE_WIDGET,
-- META_LEAD_ADS, and INDIAMART.
--
-- Apply once as arohha_owner, after 011:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 012_expand_crm_providers.sql
-- =====================================================================

BEGIN;

DO $preconditions$
BEGIN
    IF current_user <> 'arohha_owner' THEN
        RAISE EXCEPTION 'apply this migration as arohha_owner, not %', current_user;
    END IF;
END
$preconditions$;

DO $alter_provider$
DECLARE
    cname TEXT;
BEGIN
    SELECT conname INTO cname
    FROM pg_constraint
    WHERE conrelid = 'integrations'::regclass
      AND contype = 'c'
      AND pg_get_constraintdef(oid) LIKE '%SHOPIFY%'
    LIMIT 1;
    IF cname IS NOT NULL THEN
        EXECUTE format('ALTER TABLE integrations DROP CONSTRAINT %I', cname);
    END IF;
END
$alter_provider$;

ALTER TABLE integrations
    ADD CONSTRAINT integrations_provider_check CHECK (provider IN (
        'SHOPIFY', 'WOOCOMMERCE', 'ZOHO_CRM', 'LEADSQUARED', 'FRESHDESK', 'PRACTO', 'HEALTHPLIX',
        'GENERIC_WEBHOOK', 'GOOGLE_SHEETS', 'WEBSITE_WIDGET', 'META_LEAD_ADS', 'INDIAMART'
    ));

COMMIT;
