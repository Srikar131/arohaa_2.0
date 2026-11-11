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
# The same database roles the fact loader uses.
for name in DATABASE_URL BILLING_DATABASE_URL; do
  value="$(grep "^$name=" "$loader_env" | head -n 1 | cut -d= -f2-)"
  [ -n "$value" ] || { echo "$loader_env has no $name line" >&2; exit 1; }
  set_line "$name" "$value"
done

compose() {
  sudo docker compose --env-file "$stack_env" --env-file "$voice_env" -f "$compose_file" "$@"
}

compose build voice-worker
compose up -d --force-recreate livekit-server voice-worker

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
