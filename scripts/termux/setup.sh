#!/usr/bin/env bash
set -euo pipefail

# Idempotent first-time setup and safe upgrade helper.
# NEVER overwrites existing .env, SQLite DB, master.key, workspaces, or backups.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/backend"
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"

bash "${SCRIPT_DIR}/install-deps.sh"

echo "[termux-ai-os] Ensuring persistent storage directories under ${DATA_DIR}..."
mkdir -p \
  "${DATA_DIR}/db" \
  "${DATA_DIR}/secrets" \
  "${DATA_DIR}/plugins" \
  "${DATA_DIR}/workspaces/agents" \
  "${DATA_DIR}/logs" \
  "${DATA_DIR}/backups" \
  "${DATA_DIR}/mcp" \
  "${DATA_DIR}/run"
chmod 700 "${DATA_DIR}" "${DATA_DIR}/db" "${DATA_DIR}/secrets" "${DATA_DIR}/backups" "${DATA_DIR}/run"

ENV_FILE="${BACKEND_DIR}/.env"
if [ ! -f "${ENV_FILE}" ]; then
  cp "${SCRIPT_DIR}/.env.production.example" "${ENV_FILE}"
  chmod 600 "${ENV_FILE}"
  echo "[termux-ai-os] Created protected ${ENV_FILE} (mode 0600)."
else
  chmod 600 "${ENV_FILE}" || true
  echo "[termux-ai-os] Preserving existing ${ENV_FILE}."
fi

if [ ! -f "${REPO_ROOT}/frontend/dist/index.html" ]; then
  echo "[termux-ai-os] WARNING: frontend/dist/index.html not found." >&2
  echo "  Build frontend/dist on a dev machine ('cd frontend && npm run build') and copy it here." >&2
fi

echo "[termux-ai-os] Setup complete. Start with: bash scripts/termux/start.sh"
