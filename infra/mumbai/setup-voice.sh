#!/usr/bin/env bash
# Brings up the call path on the Mumbai server: LiveKit and the voice worker. Run it from the
# repository root on the server, after infra/mumbai/setup-data.sh and infra/mumbai/load-facts.sh:
#
#     bash infra/mumbai/setup-voice.sh
#
# Safe to run again: it rebuilds the worker image from the code on disk and restarts both
# services. Before the first run, put these in .secrets/ (mode 600, never printed):
#     .secrets/gcp-vertex.json     the Google service-account key for Vertex AI
#     .secrets/voice.env           with the lines SARVAM_API_KEY=... and GOOGLE_VERTEX_PROJECT_ID=...
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
secrets="$root/.secrets"
stack_env="$secrets/stack.env"
loader_env="$secrets/loader.env"
voice_env="$secrets/voice.env"
vertex_key="$secrets/gcp-vertex.json"
compose_file="$root/infra/docker/docker-compose.mumbai.yml"

for needed in "$stack_env" "$loader_env"; do
  [ -f "$needed" ] || { echo "missing $needed: run infra/mumbai/setup-data.sh first" >&2; exit 1; }
done
[ -f "$vertex_key" ] || { echo "missing $vertex_key" >&2; exit 1; }
touch "$voice_env"
chmod 600 "$voice_env"
# The worker runs as its own user inside the container and must be able to read the key. The
# folder around it stays closed to every other user on the server.
chmod 700 "$secrets"
chmod 644 "$vertex_key"

has_line() { grep -q "^$1=." "$voice_env"; }
set_line() { has_line "$1" || echo "$1=$2" >>"$voice_env"; }
for needed in SARVAM_API_KEY GOOGLE_VERTEX_PROJECT_ID; do
  has_line "$needed" || { echo "$voice_env has no $needed line" >&2; exit 1; }
done

# LiveKit's API key and secret, created once.
set_line LIVEKIT_API_KEY "API$(openssl rand -hex 6)"
set_line LIVEKIT_API_SECRET "$(openssl rand -hex 32)"
set_line WORKER_LOGS_TOKEN "$(openssl rand -hex 32)"
# The three keys behind the consent rows, created once and never printed: the root key that
# wraps each caller's own key, and the masters of the per-tenant lookup and chain keys. Losing
# them makes every stored caller number unreadable and the consent chain unverifiable, so
# .secrets/voice.env belongs in the server's backup.
for name in CONSENT_ROOT_KEY CONSENT_LOOKUP_MASTER CONSENT_CHAIN_MASTER; do
  set_line "$name" "$(openssl rand -hex 32)"
done
# The same database roles the fact loader uses.
for name in DATABASE_URL BILLING_DATABASE_URL; do
  value="$(grep "^$name=" "$loader_env" | head -n 1 | cut -d= -f2-)"
  [ -n "$value" ] || { echo "$loader_env has no $name line" >&2; exit 1; }
  set_line "$name" "$value"
done

compose() {
  sudo docker compose --env-file "$stack_env" --env-file "$voice_env" -f "$compose_file" "$@"
}

# Arohha's own line is a house account: metered at ₹6.00 a minute like any other, on credit up
# to ₹10,000, so its calls need no top-up. Created once; an existing account is left alone.
# shellcheck disable=SC1090
platform_password="$(. "$stack_env" && echo "$AROHHA_PLATFORM_DB_PASSWORD")"
compose exec -T -e PGPASSWORD="$platform_password" postgres \
  psql -v ON_ERROR_STOP=1 -q -h 127.0.0.1 -U arohha_platform -d arohha -c \
  "INSERT INTO billing_accounts (tenant_id, billing_mode, credit_limit_paise)
   SELECT tenant_id, 'POSTPAID_ENTERPRISE', 1000000 FROM tenants WHERE slug = 'arohha'
   ON CONFLICT (tenant_id) DO NOTHING"

compose build voice-worker
compose up -d --force-recreate livekit-server voice-worker billing-settler billing-reconciler

# Wait until the worker says it can reach LiveKit.
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8088/readyz >/dev/null 2>&1; then
    echo "the call path is up: LiveKit on 127.0.0.1:7880, the worker on 127.0.0.1:8088"
    exit 0
  fi
  sleep 2
done
echo "the worker is not ready; its last log lines:" >&2
compose logs --tail 40 livekit-server voice-worker >&2
exit 1
