#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m pip install --upgrade pyinstaller
python3 -m PyInstaller --noconfirm --clean --onefile --name Debloater \
  --add-data "web:web" run.py

echo
echo "Built: dist/Debloater"
