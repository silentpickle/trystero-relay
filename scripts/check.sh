#!/usr/bin/env bash
# Static analysis only: the pre-commit hook runs this. Tests run separately (scripts/test.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== ruff check";  uv run ruff check .
echo "=== ruff format"; uv run ruff format --check .
echo "=== mypy";        uv run mypy
echo "=== vulture";     uv run vulture
echo "=== shellcheck";  shellcheck --severity=style scripts/*.sh stats/*.sh .githooks/pre-commit
[[ -d node_modules ]] || npm ci
echo "=== node";         npm run --silent check
