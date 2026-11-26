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
compose exec -T postgres psql -v ON_ERROR_STOP=1 -U arohha_owner -d arohha <<'SQL'
BEGIN;

ALTER TABLE tenants DISABLE TRIGGER trg_tenants_never_deleted;
ALTER TABLE ledger_journal_entries DISABLE TRIGGER trg_ledger_immutable;
ALTER TABLE dpdp_consent_audit_ledger DISABLE TRIGGER trg_consent_immutable;

TRUNCATE TABLE
  webhook_deliveries,
  webhook_endpoints,
  integrations,
  outbox_events,
  whatsapp_messages,
  mcp_tool_invocations,
  enterprise_mcp_tools,
  dpdp_erasure_requests,
  dpdp_consent_audit_ledger,
  data_principal_keys,
  recipient_preferences,
  loopback_verifications,
  call_cogs_audit,
  needs_you_escalations,
  prosody_finetune_dataset,
  campaign_leads,
  call_sessions,
  campaigns,
  customer_memory,
  tenant_agents,
  tenant_phoneme_lexicons,
  tenant_fact_graphs,
  uploads,
  telecom_number_inventory,
  gst_invoices,
  payments,
  ledger_journal_entries,
  billing_accounts,
  api_keys,
  idempotency_keys,
  audit_logs,
  users_rbac,
  tenants
CASCADE;

ALTER TABLE tenants ENABLE ALWAYS TRIGGER trg_tenants_never_deleted;
ALTER TABLE ledger_journal_entries ENABLE TRIGGER trg_ledger_immutable;
ALTER TABLE dpdp_consent_audit_ledger ENABLE TRIGGER trg_consent_immutable;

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
