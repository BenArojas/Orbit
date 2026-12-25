#!/usr/bin/env bash
# Direct backend virtualenv Python runner (bypasses `uv run` lock/cache checks
# and works from either repo root or backend/).
# Usage:
#   ./scripts/backend-python.sh -m pytest backend/tests/test_fibonacci.py -q
#   ./scripts/backend-python.sh -c "import main; print('ok')"
#   ./scripts/backend-python.sh scripts/check-sidecar-boundary.py
set -euo pipefail

CALLER_PWD="$(pwd)"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$REPO_ROOT/backend"
VENV_PY="${ORBIT_BACKEND_VENV:-$BACKEND_DIR/.venv}/bin/python"

ARGS=()
for arg in "$@"; do
  if [[ "$arg" != -* && -e "$CALLER_PWD/$arg" ]]; then
    ARGS+=("$CALLER_PWD/$arg")
  else
    ARGS+=("$arg")
  fi
done

export PYTHONPATH="$BACKEND_DIR${PYTHONPATH:+:$PYTHONPATH}"
export NUMBA_CACHE_DIR="${NUMBA_CACHE_DIR:-${TMPDIR:-/tmp}/orbit-numba-cache}"
cd "$BACKEND_DIR"

if [[ -x "$VENV_PY" ]]; then
  exec "$VENV_PY" "${ARGS[@]}"
fi

exec uv run python "${ARGS[@]}"
