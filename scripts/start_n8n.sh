#!/usr/bin/env bash
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"
command -v npm >/dev/null 2>&1 || { echo "Node.js/npm is required to run n8n with npm." >&2; exit 1; }
mkdir -p "$PROJECT_ROOT/data/n8n"
chmod 700 "$PROJECT_ROOT/data/n8n"
export N8N_USER_FOLDER="$PROJECT_ROOT/data/n8n"
export GENERIC_TIMEZONE="Asia/Kolkata"
export N8N_HOST="127.0.0.1"
export N8N_PORT="5678"
export N8N_PROTOCOL="http"
export N8N_SECURE_COOKIE="false"
N8N_VERSION="${N8N_VERSION:-2.49.8}"
# npm exec downloads n8n into npm's local cache; it does not install a system-wide service.
exec npm exec --yes --package="n8n@${N8N_VERSION}" -- n8n start
