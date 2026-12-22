#!/usr/bin/env bash
set -euo pipefail

# Start Termux AI OS in production mode serving frontend/dist (no Vite required).
# Usage:
#   bash scripts/termux/start.sh             # foreground
#   bash scripts/termux/start.sh --daemon    # background with PID file
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/backend"
VENV_PYTHON="${BACKEND_DIR}/.venv/bin/python"
ENV_FILE="${BACKEND_DIR}/.env"

if [ ! -x "${VENV_PYTHON}" ]; then
  echo "[termux-ai-os] ERROR: Virtualenv missing. Run scripts/termux/setup.sh first." >&2
  exit 1
fi

if [ -f "${ENV_FILE}" ]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"
RUN_DIR="${DATA_DIR}/run"
LOG_DIR="${DATA_DIR}/logs"
PID_FILE="${RUN_DIR}/control-plane.pid"
LOG_FILE="${LOG_DIR}/control-plane.log"
HOST="${TERMUX_AI_OS_HOST:-127.0.0.1}"
PORT="${TERMUX_AI_OS_PORT:-8000}"

mkdir -p "${RUN_DIR}" "${LOG_DIR}"
chmod 700 "${RUN_DIR}" "${LOG_DIR}"

if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "[termux-ai-os] Already running (PID $(cat "${PID_FILE}"))."
  exit 0
fi

export TERMUX_AI_OS_ENV="${TERMUX_AI_OS_ENV:-production}"
export TERMUX_AI_OS_SERVE_FRONTEND="${TERMUX_AI_OS_SERVE_FRONTEND:-true}"

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

cd "${BACKEND_DIR}"

if [ "${1:-}" = "--daemon" ]; then
  nohup "${VENV_PYTHON}" -m uvicorn app.asgi:app \
    --host "${HOST}" \
    --port "${PORT}" \
    --no-access-log \
    --timeout-graceful-shutdown 15 \
    >>"${LOG_FILE}" 2>&1 &
  echo "$!" >"${PID_FILE}"
  echo "[termux-ai-os] Started in background (PID $!, http://${HOST}:${PORT})."
  echo "[termux-ai-os] Logs: ${LOG_FILE}"
else
  "${VENV_PYTHON}" -m uvicorn app.asgi:app \
    --host "${HOST}" \
    --port "${PORT}" \
    --no-access-log \
    --timeout-graceful-shutdown 15 &
  CHILD_PID="$!"
  echo "${CHILD_PID}" >"${PID_FILE}"
  cleanup() {
    if kill -0 "${CHILD_PID}" 2>/dev/null; then
      kill -TERM "${CHILD_PID}" 2>/dev/null || true
      wait "${CHILD_PID}" 2>/dev/null || true
    fi
    rm -f "${PID_FILE}"
    if command -v termux-wake-unlock >/dev/null 2>&1; then
      termux-wake-unlock || true
    fi
  }
  trap cleanup INT TERM
  trap 'rm -f "${PID_FILE}"; if command -v termux-wake-unlock >/dev/null 2>&1; then termux-wake-unlock || true; fi' EXIT
  echo "[termux-ai-os] Starting on http://${HOST}:${PORT} (env=${TERMUX_AI_OS_ENV}, PID=${CHILD_PID})..."
  wait "${CHILD_PID}"
fi
