#!/usr/bin/env bash
# Debloater, terminal-only mode (no browser, no display). Works over SSH.
# Usage: ./debloater-headless.sh [--list] [--preset minimal|recommended] [--yes] [--undo latest] ...
# Run ./debloater-headless.sh --help for every option.
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 \
     && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$candidate"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 or newer is required. Install it, then run this again." >&2
  exit 2
fi

exec "$PY" debloater_headless.py "$@"
