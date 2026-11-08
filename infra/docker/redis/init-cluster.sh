#!/bin/sh
# Forms the 6-node Redis Cluster (3 masters, 3 replicas), then waits until every node agrees.
# Safe to run again: an already-formed cluster is left as it is.
set -eu

NODES="172.31.250.11:7001 172.31.250.12:7002 172.31.250.13:7003 172.31.250.14:7004 172.31.250.15:7005 172.31.250.16:7006"
FIRST_HOST=172.31.250.11
FIRST_PORT=7001
ATTEMPTS=60

if redis-cli -h "$FIRST_HOST" -p "$FIRST_PORT" cluster info | grep -q 'cluster_state:ok'; then
  echo "cluster is already formed"
else
  # shellcheck disable=SC2086 # NODES is deliberately split into separate arguments.
  redis-cli --cluster create $NODES --cluster-replicas 1 --cluster-yes
fi

attempt=1
while [ "$attempt" -le "$ATTEMPTS" ]; do
  healthy=1
  for node in $NODES; do
    host=${node%:*}
    port=${node#*:}
    info=$(redis-cli -h "$host" -p "$port" cluster info 2>/dev/null || true)
    if ! printf '%s' "$info" | grep -q 'cluster_state:ok' \
      || ! printf '%s' "$info" | grep -q 'cluster_slots_ok:16384' \
      || ! printf '%s' "$info" | grep -q 'cluster_known_nodes:6'; then
      healthy=0
      break
    fi
  done
  if [ "$healthy" -eq 1 ]; then
    echo "cluster is healthy on all 6 nodes"
    exit 0
  fi
  attempt=$((attempt + 1))
  sleep 1
done

echo "cluster did not become healthy within $ATTEMPTS attempts" >&2
exit 1
