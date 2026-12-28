#!/usr/bin/env bash
# Copies the project to the server, builds and starts it there, and checks it and its neighbour.
# Public only once secrets.env on the server holds a tunnel token.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=_common.sh
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

HOST="$(setting deploy host)"
FOLDER="$(setting deploy folder)"
RELAY="$(setting deploy relay_port)"
STATS="$(setting deploy stats_port)"
NEIGHBOUR="$(setting deploy neighbour_health)"
readonly HOST FOLDER RELAY STATS NEIGHBOUR

# shellcheck disable=SC2029  # FOLDER is meant to expand here
ssh "${HOST}" "sudo install -d -o \$(id -un) -g \$(id -gn) '${FOLDER}'"
rsync -az --relative "${PROJECT}/./"{Dockerfile,.dockerignore,compose.yml,strfry.conf,package.json,package-lock.json,policy/ephemeral_only.py,gate/haproxy.cfg} \
  "${PROJECT}/./stats/"{relay_stats.py,with_stats.sh,page.html,page.js} "${PROJECT}/./e2e/" "${HOST}:${FOLDER}/"

ssh "${HOST}" bash -s -- "${FOLDER}" "${RELAY}" "${STATS}" "${NEIGHBOUR@Q}" <<'REMOTE'
set -euo pipefail
cd "$1"
profile=()
if [[ -f secrets.env ]] && grep -q '^TUNNEL_TOKEN=.' secrets.env; then
  profile=(--profile public)
else
  echo "deploy: no TUNNEL_TOKEN in $1/secrets.env, so the relay stays private"
fi
# Recreated each time: rsync replaces strfry.conf, and a running container keeps the old file.
sudo env "RELAY_PORT=$2" "STATS_PORT=$3" docker compose "${profile[@]}" up --detach --build --force-recreate --remove-orphans --wait
curl -fsS -o /dev/null -H 'Accept: application/nostr+json' "http://127.0.0.1:$2/" && echo "deploy: the relay answers"
curl -fsS --retry 10 --retry-all-errors --retry-delay 1 -o /dev/null "http://127.0.0.1:$2/stats/samples.json" && echo "deploy: the stats page answers"
if [[ -n "$4" ]]; then curl -fsS -o /dev/null "$4" && echo "deploy: the neighbour is up"; fi
sudo env "RELAY_PORT=$2" "STATS_PORT=$3" docker compose run --rm --build --quiet-build selftest </dev/null
REMOTE
