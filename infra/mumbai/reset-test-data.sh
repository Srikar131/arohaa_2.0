#!/usr/bin/env bash
# Pre-launch test data reset for the Mumbai server.
# Wipes all test tenants, users, fact graphs, agents, leads, calls, recordings,
# consent/ledger rows, and Redis balances while preserving global commercial config
# (billing_plans, vendor_rate_cards, voice_model_registry, sip_trunks).
#
# Usage (from /opt/arohha on the Mumbai server):
#   bash infra/mumbai/reset-test-data.sh --confirm-wipe-test-data
set -euo pipefail

if [ "${1:-}" != "--confirm-wipe-test-data" ]; then
  echo "Refusing to wipe data without --confirm-wipe-test-data" >&2
  exit 1
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
stack_env="$root/.secrets/stack.env"
compose_file="$root/infra/docker/docker-compose.mumbai.yml"

[ -f "$stack_env" ] || { echo "missing $stack_env" >&2; exit 1; }

compose() {
  sudo docker compose --env-file "$stack_env" -f "$compose_file" "$@"
}

echo "Wiping tenant test data from PostgreSQL (preserving billing_plans, vendor_rate_cards, voice_model_registry, sip_trunks)..."
compose exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d arohha <<'SQL'
BEGIN;

ALTER TABLE tenants DISABLE TRIGGER trg_tenants_never_deleted;
ALTER TABLE ledger_journal_entries DISABLE TRIGGER trg_ledger_immutable;
ALTER TABLE dpdp_consent_audit_ledger DISABLE TRIGGER trg_consent_immutable;

UPDATE voice_model_registry SET promoted_by = NULL WHERE promoted_by IS NOT NULL;
DELETE FROM sip_trunks WHERE tenant_id IS NOT NULL;

DELETE FROM webhook_deliveries;
DELETE FROM webhook_endpoints;
DELETE FROM integrations;
DELETE FROM outbox_events;
DELETE FROM whatsapp_messages;
DELETE FROM mcp_tool_invocations;
DELETE FROM enterprise_mcp_tools;
DELETE FROM dpdp_erasure_requests;
DELETE FROM dpdp_consent_audit_ledger;
DELETE FROM data_principal_keys;
DELETE FROM recipient_preferences;
DELETE FROM loopback_verifications;
DELETE FROM call_cogs_audit;
DELETE FROM needs_you_escalations;
DELETE FROM prosody_finetune_dataset;
DELETE FROM customer_memory;
DELETE FROM campaign_leads;
DELETE FROM ledger_journal_entries;
DELETE FROM call_sessions;
DELETE FROM campaigns;
DELETE FROM tenant_agents;
DELETE FROM tenant_phoneme_lexicons;
DELETE FROM tenant_fact_graphs;
DELETE FROM uploads;
UPDATE telecom_number_inventory
SET assigned_tenant_id = NULL,
    assigned_agent_id = NULL
WHERE provider <> 'BYOT';
DELETE FROM telecom_number_inventory WHERE provider = 'BYOT';
DELETE FROM gst_invoices;
DELETE FROM payments;
DELETE FROM billing_accounts;
DELETE FROM api_keys;
DELETE FROM idempotency_keys;
DELETE FROM audit_logs;
DELETE FROM users_rbac;
DELETE FROM tenants;

ALTER TABLE tenants ENABLE ALWAYS TRIGGER trg_tenants_never_deleted;
ALTER TABLE ledger_journal_entries ENABLE TRIGGER trg_ledger_immutable;
ALTER TABLE dpdp_consent_audit_ledger ENABLE TRIGGER trg_consent_immutable;

INSERT INTO voice_model_registry
    (model_id, display_name, base_provider, supported_languages, sample_utterance)
VALUES
    ('sarvam-bulbul-v4-flash', 'Sarvam Bulbul v4 Flash', 'SARVAM_BULBUL_API',
     ARRAY['te-IN', 'hi-IN', 'en-IN'], 'నమస్కారం, మీకు ఏ సహాయం కావాలి?')
ON CONFLICT (model_id) DO NOTHING;

COMMIT;
SQL

echo "Clearing Redis cluster wallet & lead state..."
for node_port in "redis-1:7001" "redis-2:7002" "redis-3:7003" "redis-4:7004" "redis-5:7005" "redis-6:7006"; do
  svc="${node_port%%:*}"
  port="${node_port##*:}"
  compose exec -T "$svc" redis-cli -p "$port" FLUSHALL >/dev/null 2>&1 || true
done

echo "Clearing call recordings volume..."
compose exec -T --user root voice-worker sh -c 'rm -rf /var/lib/arohha/recordings/*' >/dev/null 2>&1 || true

echo "Reset complete. Global billing_plans, vendor_rate_cards, voice_model_registry, and sip_trunks were preserved."
