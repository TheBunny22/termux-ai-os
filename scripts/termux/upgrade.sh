#!/usr/bin/env bash
set -euo pipefail

# Safe upgrade helper: backs up existing SQLite DB, updates production Python
# dependencies ONLY, and NEVER overwrites .env, db/, secrets/, or workspaces/.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"

if [ -f "${DATA_DIR}/db/termux_ai_os.db" ]; then
  echo "[termux-ai-os] Creating pre-upgrade backup..."
  bash "${SCRIPT_DIR}/backup.sh"
fi

echo "[termux-ai-os] Stopping server if running..."
bash "${SCRIPT_DIR}/stop.sh"

echo "[termux-ai-os] Refreshing runtime dependencies and verifying directories..."
bash "${SCRIPT_DIR}/setup.sh"

echo "[termux-ai-os] Upgrade complete. Existing data preserved."
echo "[termux-ai-os] Start with: bash scripts/termux/start.sh --daemon"
