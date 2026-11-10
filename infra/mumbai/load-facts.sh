#!/usr/bin/env bash
# Stores a tenant's fact list in the Mumbai database. Run it from the repository root on the
# server, after infra/mumbai/setup-data.sh:
#
#     bash infra/mumbai/load-facts.sh                      (Arohha's own list)
#     bash infra/mumbai/load-facts.sh tenants/<slug>/facts.toml
#
# The first load for a tenant also needs these two lines in .secrets/loader.env:
#     TENANT_OWNER_MOBILE_E164=+91...
#     TENANT_FALLBACK_HUMAN_E164=+91...
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
facts="$(realpath "${1:-$root/tenants/arohha/facts.toml}")"
loader_env="$root/.secrets/loader.env"
uv_version="0.12.1"

export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf "https://astral.sh/uv/$uv_version/install.sh" | sh
fi

cd "$root/apps/voice-orchestrator"
uv run --frozen --no-dev python load_fact_list.py "$facts" --env-file "$loader_env"
