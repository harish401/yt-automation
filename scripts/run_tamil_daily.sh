#!/usr/bin/env bash
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE_ENV="${MYSTERYMIND_TAMIL_ENV:-$PROJECT_ROOT/config/channels/tamil.env}"
if [[ ! -f "$PROFILE_ENV" ]]; then
  echo "Missing Tamil channel profile: $PROFILE_ENV" >&2
  exit 78
fi
set -a
# shellcheck disable=SC1090
source "$PROFILE_ENV"
set +a
cd "$PROJECT_ROOT"
# The current Tamil command is checkpointed rendering only.  Keep this worker
# explicit until the source-audited Tamil publish command is enabled.
exec "$PROJECT_ROOT/.venv/bin/python" -m mysterymind tamil-video \
  --job-id "tamil-$(date -u +%Y%m%d-%H%M%S)"
