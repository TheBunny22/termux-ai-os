#!/usr/bin/env bash
set -euo pipefail

# Graceful shutdown via SIGTERM with bounded wait before SIGKILL.
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"
PID_FILE="${DATA_DIR}/run/control-plane.pid"

if [ ! -f "${PID_FILE}" ]; then
  echo "[termux-ai-os] No PID file found (${PID_FILE}). Not running."
  exit 0
fi

PID="$(cat "${PID_FILE}")"
if ! kill -0 "${PID}" 2>/dev/null; then
  echo "[termux-ai-os] Process ${PID} already exited. Cleaning stale PID file."
  rm -f "${PID_FILE}"
  exit 0
fi

echo "[termux-ai-os] Sending SIGTERM to PID ${PID}..."
kill -TERM "${PID}"

for _ in $(seq 1 15); do
  if ! kill -0 "${PID}" 2>/dev/null; then
    rm -f "${PID_FILE}"
    if command -v termux-wake-unlock >/dev/null 2>&1; then
      termux-wake-unlock || true
    fi
    echo "[termux-ai-os] Stopped gracefully."
    exit 0
  fi
  sleep 1
done

echo "[termux-ai-os] Process did not stop within 15s; sending SIGKILL..."
kill -KILL "${PID}" 2>/dev/null || true
rm -f "${PID_FILE}"
if command -v termux-wake-unlock >/dev/null 2>&1; then
  termux-wake-unlock || true
fi
echo "[termux-ai-os] Force stopped."
