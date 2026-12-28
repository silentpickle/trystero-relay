#!/bin/sh
# Runs the relay with the stats helper beside it. If the helper dies it is started again; the relay does not notice.
set -eu
RETRY_SECONDS=5

while true; do
  nice -n 19 python3 /app/stats/relay_stats.py || echo "stats: stopped, starting again in ${RETRY_SECONDS}s" >&2
  sleep "${RETRY_SECONDS}"
done &

exec /app/strfry --config /etc/strfry.conf relay
