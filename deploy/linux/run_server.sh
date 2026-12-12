#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$APP_DIR"

PY_BIN="${APP_DIR}/.venv/bin/python"
if [ ! -x "$PY_BIN" ]; then
  PY_BIN="$(command -v python3)"
fi

mkdir -p "${APP_DIR}/data"
echo "Starting GB200 Triage Supervisor in background (logs: data/server.log)..."
nohup "$PY_BIN" "${APP_DIR}/run_forever.py" >> "${APP_DIR}/data/server.log" 2>&1 &
echo $! > "${APP_DIR}/data/server.pid"
echo "Running with PID $(cat "${APP_DIR}/data/server.pid"). Healthcheck: http://127.0.0.1:8000/health"
