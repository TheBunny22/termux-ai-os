#!/usr/bin/env bash
set -euo pipefail

# Safely restore a verified SQLite backup from backups/.
# Always creates a pre-restore safety backup before touching the active DB.
if [ $# -ne 1 ]; then
  echo "Usage: bash scripts/termux/restore.sh <backup-filename.db>" >&2
  exit 1
fi

BACKUP_NAME="$(basename "$1")"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"
DB_PATH="${DATA_DIR}/db/termux_ai_os.db"
BACKUP_DIR="${DATA_DIR}/backups"
SRC_PATH="${BACKUP_DIR}/${BACKUP_NAME}"
VENV_PYTHON="${REPO_ROOT}/backend/.venv/bin/python"
PYTHON_BIN="${VENV_PYTHON}"
if [ ! -x "${PYTHON_BIN}" ]; then
  PYTHON_BIN="python3"
fi

if [ ! -f "${SRC_PATH}" ]; then
  echo "[termux-ai-os] ERROR: Backup file not found: ${SRC_PATH}" >&2
  exit 1
fi

PID_FILE="${DATA_DIR}/run/control-plane.pid"
if [ -f "${PID_FILE}" ] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "[termux-ai-os] Stop the running server first ('bash scripts/termux/stop.sh')." >&2
  exit 1
fi

if [ -f "${DB_PATH}" ]; then
  echo "[termux-ai-os] Taking pre-restore safety backup..."
  bash "${SCRIPT_DIR}/backup.sh"
fi

"${PYTHON_BIN}" - "$SRC_PATH" "$DB_PATH" <<'PY'
import os, sqlite3, sys
src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
try:
    row = src.execute("PRAGMA integrity_check;").fetchone()
    if not row or str(row[0]).lower() != "ok":
        raise SystemExit("ERROR: Source backup failed integrity check; aborting restore.")
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        check = dst.execute("PRAGMA integrity_check;").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise SystemExit("ERROR: Restored DB failed integrity check!")
    finally:
        dst.close()
finally:
    src.close()
os.chmod(dst_path, 0o600)
print(f"[termux-ai-os] Restored successfully from {src_path}")
PY
