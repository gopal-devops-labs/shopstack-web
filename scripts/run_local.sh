#!/usr/bin/env bash
# Run the web tier on this machine, without containers, on :8080.
# It needs a running API at API_BASE_URL (default http://localhost:8000); without
# one, pages show "temporarily unavailable" while /healthz and /readyz stay up.
# To run the whole store (web + API), see the shopstack system repo.
set -euo pipefail

cd "$(dirname "$0")/.."
VENV_BIN="${VENV_BIN:-.venv/bin}"
WEB_PORT="${WEB_PORT:-8080}"
WEB_HOST="${WEB_HOST:-127.0.0.1}"

if [[ ! -x "$VENV_BIN/uvicorn" ]]; then
  echo "Virtual environment not found. Run: make setup" >&2
  exit 1
fi

if [[ -f .env ]]; then
  # Load KEY=value lines from .env, but variables already set in the shell win.
  while IFS='=' read -r key value || [[ -n "$key" ]]; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    if [[ -z "${!key+x}" ]]; then export "$key=$value"; fi
  done < .env
else
  echo "No .env file; using defaults (copy .env.example to .env to change them)."
fi

echo "==> Starting web UI on http://localhost:$WEB_PORT (API: ${API_BASE_URL:-http://localhost:8000})  Ctrl-C to stop"
exec "$VENV_BIN/uvicorn" --factory shopstack_web.main:create_app \
  --host "$WEB_HOST" --port "$WEB_PORT" --no-access-log
