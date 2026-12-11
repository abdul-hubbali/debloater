#!/usr/bin/env bash
# Start Debloater from this folder. No Python packages are required.
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3.10 or newer is required. Install it, then run this again." >&2
  exit 1
fi

exec python3 -m debloater "$@"
