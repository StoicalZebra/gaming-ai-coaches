#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# Compile native macOS Swift hotkey + game controller bridge if missing or updated
if [[ ! -x "bridge/input-bridge" || "bridge/InputBridge.swift" -nt "bridge/input-bridge" ]]; then
  echo "Compiling native macOS input bridge (Swift)..."
  swiftc -O \
    -framework Foundation \
    -framework CoreGraphics \
    -framework ApplicationServices \
    -framework GameController \
    bridge/InputBridge.swift -o bridge/input-bridge
fi

# Compile native macOS WoW window finder helper if missing or updated
if [[ ! -x "bridge/find-window" || "bridge/FindWindow.swift" -nt "bridge/find-window" ]]; then
  echo "Compiling native macOS window finder (Swift)..."
  swiftc -O \
    -framework Foundation \
    -framework CoreGraphics \
    bridge/FindWindow.swift -o bridge/find-window
fi

PORT="${PORT:-8765}"
if [[ -f ".env" ]]; then
  ENV_PORT=$(grep -E '^PORT=' .env | tail -n 1 | cut -d '=' -f2- | tr -d '[:space:]')
  if [[ -n "${ENV_PORT:-}" ]]; then
    PORT="$ENV_PORT"
  fi
fi

# Open browser slightly after server starts
(sleep 1 && open "http://127.0.0.1:${PORT}") &

exec python3 server.py
