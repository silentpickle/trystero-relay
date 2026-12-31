#!/usr/bin/env bash
# Gives the relay its public address, once: makes a Cloudflare Tunnel and its DNS name, and keeps its token on the server.
#
#   scripts/open_tunnel.sh login    prints a link; approve it in any browser and pick the hostname's domain
#   scripts/open_tunnel.sh finish   makes the tunnel, then removes the approval, which could manage every tunnel
#
# Then scripts/deploy.sh. The token is never printed.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=_common.sh
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

HOST="$(setting deploy host)"
FOLDER="$(setting deploy folder)"
NAME="$(setting deploy hostname)"
CLOUDFLARED="$(sed -n 's/^ *image: \(cloudflare\/cloudflared:.*\)/\1/p' "${PROJECT}/compose.yml")"
readonly HOST FOLDER NAME CLOUDFLARED
[[ -n "${CLOUDFLARED}" ]] || { echo "open_tunnel: compose.yml names no cloudflared image" >&2; exit 1; }

case "${1:-}" in
login)
  ssh "${HOST}" bash -s -- "${CLOUDFLARED@Q}" <<'REMOTE'
set -euo pipefail
sudo docker rm -f trystero-login >/dev/null 2>&1 || true
sudo install -d -m 700 -o 65532 -g 65532 /root/trystero-login
sudo docker run -d --name trystero-login -v /root/trystero-login:/home/nonroot/.cloudflared \
  "$1" tunnel --no-autoupdate login >/dev/null
until sudo docker logs trystero-login 2>&1 | grep -o 'https://dash.cloudflare.com/.*'; do sleep 1; done
REMOTE
  ;;
finish)
  ssh "${HOST}" bash -s -- "${FOLDER@Q}" "${NAME@Q}" "${CLOUDFLARED@Q}" <<'REMOTE'
set -euo pipefail
sudo test -f /root/trystero-login/cert.pem || { echo "open_tunnel: not approved yet" >&2; exit 1; }
readonly image="$3"
cloudflared() {
  sudo docker run --rm -v /root/trystero-login:/home/nonroot/.cloudflared "${image}" tunnel "$@"
}
trap 'sudo docker rm -f trystero-login >/dev/null 2>&1; sudo rm -rf /root/trystero-login' EXIT
cloudflared create trystero-relay
cloudflared route dns trystero-relay "$2"
umask 077
printf 'TUNNEL_TOKEN=%s\n' "$(cloudflared token trystero-relay)" >"$1/secrets.env"
echo "open_tunnel: $2 leads to the relay once deployed"
REMOTE
  ;;
*)
  echo "usage: scripts/open_tunnel.sh login|finish" >&2
  exit 2
  ;;
esac
