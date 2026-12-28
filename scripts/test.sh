#!/usr/bin/env bash
# Builds the image, starts it on a spare port, and lets real Trystero peers meet through it.
set -euo pipefail
cd "$(dirname "$0")/.."

export RELAY_PORT="${RELAY_PORT:-17777}"
export STATS_PORT="${STATS_PORT:-17778}"
compose=(docker compose --project-name trystero-relay-test)

uv run pytest -q
trap '"${compose[@]}" down --volumes' EXIT
"${compose[@]}" up --detach --build --wait
"${compose[@]}" run --rm --build selftest
curl -fsS -o /dev/null "http://127.0.0.1:${RELAY_PORT}/stats/samples.json"
echo "the stats page answers through the gate"
