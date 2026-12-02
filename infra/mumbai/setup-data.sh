#!/usr/bin/env bash
# Brings up the data layer on the Mumbai server: Docker, PostgreSQL, the Redis Cluster and the
# database schema. Run it from the repository root on the server, as a user who can sudo:
#
#     bash infra/mumbai/setup-data.sh
#
# Safe to run again: each step is skipped when it is already done. Passwords are generated
# here, kept in .secrets/ (mode 600) and never printed.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
secrets="$root/.secrets"
stack_env="$secrets/stack.env"
loader_env="$secrets/loader.env"
compose_file="$root/infra/docker/docker-compose.mumbai.yml"
migrations="$root/packages/database/migrations"
migration="$migrations/001_init_arohha_schema.sql"

# 1. Docker Engine and the Compose plugin, from Docker's own apt repository.
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  sudo chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091
  codename="$(. /etc/os-release && echo "$VERSION_CODENAME")"
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $codename stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
sudo systemctl enable --now docker

compose() {
  sudo docker compose --env-file "$stack_env" -f "$compose_file" "$@"
}

# 2. Credentials, created once.
mkdir -p "$secrets"
chmod 700 "$secrets"
if [ ! -f "$stack_env" ]; then
  secret() { openssl rand -hex 24; }
  umask 077
  {
    echo "POSTGRES_PASSWORD=$(secret)"
    echo "AROHHA_OWNER_DB_PASSWORD=$(secret)"
    echo "AROHHA_APP_DB_PASSWORD=$(secret)"
    echo "AROHHA_PLATFORM_DB_PASSWORD=$(secret)"
  } >"$stack_env"
  echo "created $stack_env"
fi
chmod 600 "$stack_env"

# 3. PostgreSQL and the six Redis nodes, then the one-shot job that forms the cluster.
compose up -d --wait postgres redis-1 redis-2 redis-3 redis-4 redis-5 redis-6
compose run --rm redis-cluster-init

# 4. The schema, applied once as arohha_owner.
psql_owner() {
  compose exec -T postgres psql -v ON_ERROR_STOP=1 -U arohha_owner -d arohha "$@"
}
if [ "$(psql_owner -tAc "SELECT to_regclass('public.tenants') IS NOT NULL")" = "t" ]; then
  echo "the schema is already applied"
else
  psql_owner -q -f - <"$migration"
  echo "applied the schema"
fi
# Later migrations, each applied once. The check is something only that migration creates.
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_calls_reserved_means_answered')")" = "t" ]; then
  echo "migration 002 is already applied"
else
  psql_owner -q -f - <"$migrations/002_call_billing_guard.sql"
  echo "applied migration 002 (calls that run out of balance)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'uq_campaigns_one_lead_inbox')")" = "t" ]; then
  echo "migration 003 is already applied"
else
  psql_owner -q -f - <"$migrations/003_lead_intake.sql"
  echo "applied migration 003 (lead intake)"
fi
if [ "$(psql_owner -tAc "SELECT to_regclass('public.billing_plans') IS NOT NULL")" = "t" ]; then
  echo "migration 004 is already applied"
else
  psql_owner -q -f - <"$migrations/004_plans_cogs_agents_trunks.sql"
  echo "applied migration 004 (dynamic plans, rate cards, trunks, agents, memory)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='users_rbac' AND column_name='password_hash')")" = "t" ]; then
  echo "migration 005 is already applied"
else
  psql_owner -q -f - <"$migrations/005_v1_auth_and_plan_voice.sql"
  echo "applied migration 005 (user password auth and plan voice profiles)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='tenant_agents'::regclass AND pg_get_constraintdef(oid) LIKE '%OUTBOUND_SALES%')")" = "t" ]; then
  echo "migration 006 is already applied"
else
  psql_owner -q -f - <"$migrations/006_outbound_sales_role.sql"
  echo "applied migration 006 (OUTBOUND_SALES agent role)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='campaigns' AND column_name='calling_window')")" = "t" ]; then
  echo "migration 007 is already applied"
else
  psql_owner -q -f - <"$migrations/007_campaign_calling_window.sql"
  echo "applied migration 007 (per-campaign calling_window)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='tenant_agents' AND column_name='deleted_at')")" = "t" ]; then
  echo "migration 008 is already applied"
else
  psql_owner -q -f - <"$migrations/008_agent_delete_support.sql"
  echo "applied migration 008 (agent delete support)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='telecom_number_inventory' AND column_name='assigned_agent_id')")" = "t" ]; then
  echo "migration 009 is already applied"
else
  psql_owner -q -f - <"$migrations/009_numbers_routing_and_agent_binding.sql"
  echo "applied migration 009 (numbers routing and agent binding)"
fi
if [ "$(psql_owner -tAc "SELECT to_regclass('public.tenant_kyc_submissions') IS NOT NULL")" = "t" ]; then
  echo "migration 010 is already applied"
else
  psql_owner -q -f - <"$migrations/010_security_and_kyc_hardening.sql"
  echo "applied migration 010 (google sub and erasable kyc submissions)"
fi
if [ "$(psql_owner -tAc "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='campaigns' AND column_name='calling_window' AND column_default LIKE '%TRAI_09_21_IST%')")" = "t" ]; then
  echo "migration 011 is already applied"
else
  psql_owner -q -f - <"$migrations/011_calling_window_default_trai.sql"
  echo "applied migration 011 (campaigns dial 09:00-21:00 unless they choose 24/7)"
fi

# 5. Connection settings for the fact loader, without disturbing lines added by hand.
touch "$loader_env"
chmod 600 "$loader_env"
set_line() {
  if ! grep -q "^$1=" "$loader_env"; then
    echo "$1=$2" >>"$loader_env"
  fi
}
# shellcheck disable=SC1090
. "$stack_env"
set_line DATABASE_URL "postgresql://arohha_app:${AROHHA_APP_DB_PASSWORD}@127.0.0.1:5432/arohha"
set_line BILLING_DATABASE_URL "postgresql://arohha_platform:${AROHHA_PLATFORM_DB_PASSWORD}@127.0.0.1:5432/arohha"

# 6. Seed default shared ingress + regional DID stock as arohha_platform (holds write RLS on telecom_number_inventory).
compose exec -T -e PGPASSWORD="$AROHHA_PLATFORM_DB_PASSWORD" postgres \
  psql -v ON_ERROR_STOP=1 -q -h 127.0.0.1 -U arohha_platform -d arohha <<'SQL'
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
SQL
echo "ensured default regional DID stock"

compose ps
echo "the data layer is up"
