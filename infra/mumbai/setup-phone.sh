#!/usr/bin/env bash
# Connects the phone number on the Mumbai server: LiveKit SIP, and the voice worker told which
# number it answers. Run it from the repository root on the server, after setup-voice.sh:
#
#     bash infra/mumbai/setup-phone.sh +918012345678
#
# The number is the one Plivo delivers, in +91 form. It is remembered in .secrets/voice.env, so
# later runs need no argument. Safe to run again.
#
# Two things are done elsewhere, once:
#   1. The cloud firewall rule that lets Plivo reach this server (run from the laptop). The first
#      three ranges are Plivo India's. Plivo sends incoming calls from the last two, in the US:
#        gcloud compute firewall-rules create arohha-plivo-sip --project arohha2 \
#          --direction INGRESS --allow udp:5060,tcp:5060,udp:10000-10199 \
#          --source-ranges 15.207.90.192/31,204.89.151.128/27,204.89.151.160/27,13.52.9.0/25,18.214.109.128/25
#   2. On Plivo, the inbound trunk's primary URI must be this server's public address, port 5060.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
secrets="$root/.secrets"
stack_env="$secrets/stack.env"
voice_env="$secrets/voice.env"
compose_file="$root/infra/docker/docker-compose.mumbai.yml"

[ -f "$voice_env" ] || { echo "missing $voice_env: run infra/mumbai/setup-voice.sh first" >&2; exit 1; }

number="${1:-}"
if [ -n "$number" ]; then
  case "$number" in
    +[1-9]*) ;;
    *) echo "the number must look like +918012345678" >&2; exit 1 ;;
  esac
  sed -i '/^PHONE_NUMBER_E164=/d' "$voice_env"
  echo "PHONE_NUMBER_E164=$number" >>"$voice_env"
fi
grep -q '^PHONE_NUMBER_E164=+' "$voice_env" || { echo "give the phone number as the first argument" >&2; exit 1; }

compose() {
  sudo docker compose --env-file "$stack_env" --env-file "$voice_env" -f "$compose_file" "$@"
}

# LiveKit restarts with its Redis and webhook settings, then SIP and the worker follow it.
compose up -d --force-recreate livekit-server
sleep 3
compose up -d --force-recreate livekit-sip voice-worker

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8088/readyz >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8081/ >/dev/null 2>&1; then
    echo "the phone line is up: LiveKit SIP on port 5060, the worker on 127.0.0.1:8088"
    exit 0
  fi
  sleep 2
done
echo "the phone line is not ready; the last log lines:" >&2
compose logs --tail 40 livekit-server livekit-sip voice-worker >&2
exit 1
