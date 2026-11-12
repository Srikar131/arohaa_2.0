#!/usr/bin/env bash
# Copies the current commit to the Mumbai server, from the laptop (Git Bash), through the tunnel
# that is already open on localhost:2222 (see scripts/join-call.ps1 for how it is opened):
#
#     bash infra/mumbai/deploy.sh [setup-voice.sh] [setup-console.sh]
#
# The server's copy of every tracked folder is replaced, so a file deleted here is deleted
# there too. .secrets/ and anything else untracked at the top level is left alone. Each script
# named after it is then run on the server, in order.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
remote="srikarvaka1_gmail_com@localhost"
ssh_options=(-p 2222 -i .secrets/mumbai_ed25519 -o UserKnownHostsFile=.secrets/known_hosts
  -o HostKeyAlias=8.234.78.146 -o BatchMode=yes -o ServerAliveInterval=20)

if [ -n "$(git status --porcelain)" ]; then
  echo "there are uncommitted changes; only the last commit is copied" >&2
fi
folders="$(git ls-tree -d --name-only HEAD | tr '\n' ' ')"
git archive HEAD | ssh "${ssh_options[@]}" "$remote" \
  "cd /opt/arohha && rm -rf $folders && tar -x && echo copied $(git rev-parse --short HEAD)"
for script in "$@"; do
  ssh "${ssh_options[@]}" "$remote" "cd /opt/arohha && bash infra/mumbai/$script"
done
