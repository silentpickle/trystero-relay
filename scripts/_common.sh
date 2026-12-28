#!/usr/bin/env bash
# Shared by the scripts beside it: reads config.toml, with config.local.toml over it.

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly PROJECT

# setting TABLE KEY prints one value.
setting() {
  uv run --project "${PROJECT}" python "${PROJECT}/scripts/setting.py" "$1" "$2"
}
