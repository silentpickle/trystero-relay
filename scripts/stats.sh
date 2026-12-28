#!/usr/bin/env bash
# Opens a private line to the server's stats page. Ctrl-C closes it.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=_common.sh
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

HOST="$(setting deploy host)"
STATS="$(setting deploy stats_port)"
readonly HOST STATS

echo "Open http://127.0.0.1:${STATS}"
exec ssh -N -o ExitOnForwardFailure=yes -L "127.0.0.1:${STATS}:127.0.0.1:${STATS}" "${HOST}"
