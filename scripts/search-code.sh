#!/usr/bin/env bash
# Fast repository search that respects ignore rules even when `rg` is not on PATH.
# Usage:
#   ./scripts/search-code.sh <pattern> [path...]
#   ./scripts/search-code.sh -i <pattern> [path...]
#   ./scripts/search-code.sh --files [dir-or-filter]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ORBIT_SEARCH_ROOT:-$REPO_ROOT}"

if [[ $# -eq 0 ]]; then
  echo "Usage: $0 [--files [filter|dir]] | [flags] <pattern> [path...]" >&2
  exit 2
fi

if [[ "${1:-}" == "--files" ]]; then
  shift
  if command -v rg &>/dev/null; then
    exec rg --files "$@"
  fi
  if [[ $# -eq 0 ]]; then
    exec git ls-files --cached --others --exclude-standard
  elif [[ -e "$1" ]]; then
    exec git ls-files --cached --others --exclude-standard -- "$@"
  else
    exec sh -c 'git ls-files --cached --others --exclude-standard | grep -iE "$1"' _ "$1"
  fi
fi

if command -v rg &>/dev/null; then
  exec rg -n "$@"
fi

exec git grep -n --untracked -E "$@"
