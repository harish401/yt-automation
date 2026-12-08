#!/bin/zsh
set -euo pipefail

PROJECT_ROOT="/Users/harishs/Downloads/youtube-automation"
OLLAMA_URL="http://127.0.0.1:11434/api/tags"
OLLAMA_BIN="/opt/homebrew/bin/ollama"

cd "$PROJECT_ROOT"

# LaunchAgents can run after login while the Ollama UI/server is still closed.
# Start the local service only when its API is not already responding.
if ! /usr/bin/curl --silent --show-error --fail --max-time 2 "$OLLAMA_URL" >/dev/null 2>&1; then
  if [[ ! -x "$OLLAMA_BIN" ]]; then
    print -u2 "Ollama CLI is missing at $OLLAMA_BIN"
    exit 78
  fi

  /usr/bin/nohup "$OLLAMA_BIN" serve >/dev/null 2>&1 </dev/null &!

  for attempt in {1..60}; do
    if /usr/bin/curl --silent --show-error --fail --max-time 2 "$OLLAMA_URL" >/dev/null 2>&1; then
      break
    fi
    /bin/sleep 2
  done
fi

if ! /usr/bin/curl --silent --show-error --fail --max-time 2 "$OLLAMA_URL" >/dev/null 2>&1; then
  print -u2 "Ollama did not become ready; daily video generation was not started"
  exit 78
fi

exec "$PROJECT_ROOT/.venv/bin/python" -m mysterymind daily
