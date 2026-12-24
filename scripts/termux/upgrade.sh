#!/usr/bin/env bash
set -euo pipefail

# Safe upgrade helper: builds the dashboard, backs up the existing SQLite DB, updates
# production Python dependencies ONLY, and NEVER overwrites .env, db/, secrets/, or workspaces/.
# Usage:
#   bash scripts/termux/upgrade.sh              # build frontend/dist on this device
#   bash scripts/termux/upgrade.sh --no-build   # keep the frontend/dist you copied here
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
FRONTEND_DIR="${REPO_ROOT}/frontend"
NEW_DIST="${FRONTEND_DIR}/node_modules/.dist-new"
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"

BUILD=true
case "${1:-}" in
  "") ;;
  --no-build) BUILD=false ;;
  *)
    echo "Usage: bash scripts/termux/upgrade.sh [--no-build]" >&2
    exit 2
    ;;
esac

# Runs first, while the old version is still up: a failed build changes nothing.
if [ "${BUILD}" = true ]; then
  if ! command -v npm >/dev/null 2>&1 && command -v pkg >/dev/null 2>&1; then
    echo "[termux-ai-os] Installing Node.js to build the dashboard..."
    pkg install -y nodejs
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "[termux-ai-os] ERROR: Node.js is needed to build the dashboard." >&2
    echo "  Install it, or copy a built frontend/dist here and use --no-build." >&2
    exit 1
  fi
  echo "[termux-ai-os] Building the dashboard (this can take a few minutes)..."
  # Vite is started through node because Termux has no /usr/bin/env. Types are checked in CI.
  if ! (
    cd "${FRONTEND_DIR}" \
      && npm ci --include=dev --no-audit --no-fund \
      && node node_modules/vite/bin/vite.js build --outDir node_modules/.dist-new --emptyOutDir \
      && [ -f node_modules/.dist-new/index.html ]
  ); then
    echo "[termux-ai-os] ERROR: The dashboard build failed. Nothing was stopped or replaced." >&2
    exit 1
  fi
fi

if [ -f "${DATA_DIR}/db/termux_ai_os.db" ]; then
  echo "[termux-ai-os] Creating pre-upgrade backup..."
  bash "${SCRIPT_DIR}/backup.sh"
fi

echo "[termux-ai-os] Stopping server if running..."
bash "${SCRIPT_DIR}/stop.sh"

if [ "${BUILD}" = true ]; then
  rm -rf "${FRONTEND_DIR}/dist"
  mv "${NEW_DIST}" "${FRONTEND_DIR}/dist"
  echo "[termux-ai-os] Dashboard updated."
fi

echo "[termux-ai-os] Refreshing runtime dependencies and verifying directories..."
bash "${SCRIPT_DIR}/setup.sh"

echo "[termux-ai-os] Upgrade complete. Existing data preserved."
echo "[termux-ai-os] Start with: bash scripts/termux/start.sh --daemon"
