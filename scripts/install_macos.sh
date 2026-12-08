#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

python3 - <<'PY'
import shutil, sys
from pathlib import Path
if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11+ is required. Install it locally, then rerun this script.")
free = shutil.disk_usage(Path.cwd()).free / (1024**3)
print(f"Python {sys.version.split()[0]}; free disk {free:.1f} GB")
if free < 3:
    raise SystemExit("At least 3 GB free space is required before setup; no files were installed.")
PY

if [[ ! -f .env ]]; then
  cp .env.example .env
  chmod 600 .env
fi

python3 - <<'PY'
from pathlib import Path
import secrets
p = Path('.env')
lines = p.read_text().splitlines()
updated = []
for line in lines:
    if line.startswith('DASHBOARD_TOKEN=') and not line.partition('=')[2].strip():
        line = 'DASHBOARD_TOKEN=' + secrets.token_urlsafe(36)
    elif line.startswith('SCHEDULER_TRIGGER_TOKEN=') and not line.partition('=')[2].strip():
        line = 'SCHEDULER_TRIGGER_TOKEN=' + secrets.token_urlsafe(36)
    updated.append(line)
p.write_text('\n'.join(updated) + '\n')
p.chmod(0o600)
PY

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
mkdir -p data output logs secrets voices
chmod 700 data output logs secrets voices
echo "Setup complete. Dashboard and scheduler tokens were generated in .env without printing them."
echo "Run ./scripts/health_check.sh to inspect remaining local requirements."
