#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

PORT="${PORT:-8766}"
if [[ -f ".env" ]]; then
  ENV_PORT=$(grep -E '^PORT=' .env | tail -n 1 | cut -d '=' -f2- | tr -d '[:space:]' || true)
  if [[ -n "${ENV_PORT:-}" ]]; then
    PORT="$ENV_PORT"
  fi
fi

(sleep 1 && open "http://127.0.0.1:${PORT}") &

exec python3 server.py
