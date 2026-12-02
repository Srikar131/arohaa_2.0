#!/usr/bin/env bash
# Brings up the Control Room on the Mumbai server: the API gateway and the web console. Run it
# from the repository root on the server, after infra/mumbai/setup-voice.sh:
#
#     bash infra/mumbai/setup-console.sh
#
# Safe to run again: it rebuilds both images from the code on disk and restarts them. The
# sign-in password is generated on first run and kept in .secrets/console.env (mode 600). It is
# never printed; read it with:
#
#     sudo grep '^CONSOLE_PASSWORD=' .secrets/console.env
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
secrets="$root/.secrets"
stack_env="$secrets/stack.env"
loader_env="$secrets/loader.env"
voice_env="$secrets/voice.env"
console_env="$secrets/console.env"
compose_file="$root/infra/docker/docker-compose.mumbai.yml"

for needed in "$stack_env" "$loader_env" "$voice_env"; do
  [ -f "$needed" ] || { echo "missing $needed: run setup-data.sh and setup-voice.sh first" >&2; exit 1; }
done
touch "$console_env"
chmod 600 "$console_env"

set_line() { grep -q "^$1=." "$console_env" || echo "$1=$2" >>"$console_env"; }
from_loader() { grep "^$1=" "$loader_env" | head -n 1 | cut -d= -f2-; }

# The gateway's two database roles: its own tenant-scoped one, and the admin plane's.
app_url="$(from_loader DATABASE_URL)"
platform_url="$(from_loader BILLING_DATABASE_URL)"
[ -n "$app_url" ] && [ -n "$platform_url" ] || { echo "$loader_env has no database lines" >&2; exit 1; }
set_line DATABASE_URL "$app_url"
set_line PLATFORM_DATABASE_URL "$platform_url"
# The token the console's server shows the gateway, the console's own sign-in password, and the
# key that signs its session cookie. All created once.
set_line ADMIN_API_TOKEN "$(openssl rand -hex 32)"
set_line CONSOLE_PASSWORD "$(openssl rand -base64 18 | tr -d '/+=')"
set_line CONSOLE_SESSION_SECRET "$(openssl rand -hex 32)"
set_line CUSTOMER_SESSION_SECRET "$(openssl rand -hex 32)"
worker_logs_token="$(grep "^WORKER_LOGS_TOKEN=" "$voice_env" | head -n 1 | cut -d= -f2- || true)"
if [ -n "$worker_logs_token" ]; then
  set_line WORKER_LOGS_TOKEN "$worker_logs_token"
fi

# The customer portal gets a file of its own, rebuilt on every run from the lines below and
# nothing else. It faces customers, so the admin token, the operator password and the database
# URLs stay out of its container. Google sign-in lines are copied only if they are present.
customer_env="$secrets/customer-web.env"
customer_keys=(
  CUSTOMER_SESSION_SECRET GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET GOOGLE_REDIRECT_URI
  PUBLIC_CUSTOMER_ORIGIN NEXT_PUBLIC_APP_URL CUSTOMER_COOKIE_SECURE SUPERADMIN_WEB_URL
  TRUST_PROXY_HEADERS APP_ENV
)
: >"$customer_env.new"
chmod 600 "$customer_env.new"
for key in "${customer_keys[@]}"; do
  line="$(grep "^$key=" "$console_env" | head -n 1 || true)"
  if [ -n "$line" ]; then
    echo "$line" >>"$customer_env.new"
  fi
done
mv "$customer_env.new" "$customer_env"

compose() {
  sudo docker compose --env-file "$stack_env" --env-file "$voice_env" -f "$compose_file" "$@"
}

services=(api-gateway)
if grep -q '^  outbox-relay:' "$compose_file"; then
  services+=(outbox-relay)
fi
if grep -q '^  console:' "$compose_file"; then
  services+=(console)
fi
if grep -q '^  customer-web:' "$compose_file"; then
  services+=(customer-web)
fi
compose build "${services[@]}"
compose up -d --force-recreate "${services[@]}"

wait_for() {
  for _ in $(seq 1 30); do
    if curl -fsS "$1" >/dev/null 2>&1; then return 0; fi
    sleep 2
  done
  return 1
}
if ! wait_for http://127.0.0.1:8000/readyz; then
  echo "the gateway is not ready; its last log lines:" >&2
  compose logs --tail 40 api-gateway >&2
  exit 1
fi
echo "the gateway is up on 127.0.0.1:8000"
if [[ " ${services[*]} " == *" console "* ]]; then
  if ! wait_for http://127.0.0.1:3001/api/health; then
    echo "the console is not ready; its last log lines:" >&2
    compose logs --tail 40 console >&2
    exit 1
  fi
  echo "the Control Room is up on 127.0.0.1:3001"
fi
if [[ " ${services[*]} " == *" customer-web "* ]]; then
  if ! wait_for http://127.0.0.1:3000/api/health; then
    echo "the customer portal is not ready; its last log lines:" >&2
    compose logs --tail 40 customer-web >&2
    exit 1
  fi
  echo "the Customer Portal is up on 127.0.0.1:3000"
fi
