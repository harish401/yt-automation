#!/usr/bin/env bash
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE_ENV="${MYSTERYMIND_ENGLISH_ENV:-$PROJECT_ROOT/config/channels/english.env}"
if [[ ! -f "$PROFILE_ENV" ]]; then
  echo "Missing English channel profile: $PROFILE_ENV" >&2
  exit 78
fi
set -a
# shellcheck disable=SC1090
source "$PROFILE_ENV"
set +a
cd "$PROJECT_ROOT"
exec "$PROJECT_ROOT/.venv/bin/python" -m mysterymind daily
