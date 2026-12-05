#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${BACKEND_DIR}"

if [ -x "${BACKEND_DIR}/.venv/bin/python" ]; then
  PY="${BACKEND_DIR}/.venv/bin/python"
elif [ -x "${BACKEND_DIR}/../.venv/bin/python" ]; then
  PY="${BACKEND_DIR}/../.venv/bin/python"
else
  PY="${PYTHON:-python3}"
fi

SERVER_PORT="${SERVER_PORT:-8000}"
CLIENT_PORT="${CLIENT_PORT:-8001}"

echo "[run.sh] Initializing SQLite schema and seeding catalog..."
"${PY}" -m app.db
"${PY}" -m scripts.seed

PIDS=()
cleanup() {
  echo "[run.sh] Shutting down background processes..."
  for pid in "${PIDS[@]:-}"; do
    kill "${pid}" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

echo "[run.sh] Starting CKKS Store Server on http://localhost:${SERVER_PORT} ..."
"${PY}" -m uvicorn app.server.main:app --host 0.0.0.0 --port "${SERVER_PORT}" --reload &
PIDS+=("$!")

if [ -f "${BACKEND_DIR}/app/client/main.py" ]; then
  echo "[run.sh] Starting Local Client Crypto Service on http://localhost:${CLIENT_PORT} ..."
  "${PY}" -m uvicorn app.client.main:app --host 127.0.0.1 --port "${CLIENT_PORT}" --reload &
  PIDS+=("$!")
else
  echo "[run.sh] Note: app/client/main.py not present yet (P1 scope); skipping port ${CLIENT_PORT}."
fi

wait
