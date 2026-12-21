#!/usr/bin/env bash
set -euo pipefail

# Create a verified online SQLite backup inside ~/.local/share/termux-ai-os/backups/.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DATA_DIR="${TERMUX_AI_OS_DATA_DIR:-${HOME}/.local/share/termux-ai-os}"
DB_PATH="${DATA_DIR}/db/termux_ai_os.db"
BACKUP_DIR="${DATA_DIR}/backups"
VENV_PYTHON="${REPO_ROOT}/backend/.venv/bin/python"
PYTHON_BIN="${VENV_PYTHON}"
if [ ! -x "${PYTHON_BIN}" ]; then
  PYTHON_BIN="python3"
fi

if [ ! -f "${DB_PATH}" ]; then
  echo "[termux-ai-os] ERROR: Database not found at ${DB_PATH}." >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"
STAMP="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
DEST="${BACKUP_DIR}/termux-ai-os-${STAMP}.db"

"${PYTHON_BIN}" - "$DB_PATH" "$DEST" <<'PY'
import os, sqlite3, sys
src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=10.0)
dst = sqlite3.connect(dst_path)
try:
    src.backup(dst)
    row = dst.execute("PRAGMA integrity_check;").fetchone()
    if not row or str(row[0]).lower() != "ok":
        raise SystemExit("ERROR: Backup integrity check failed!")
finally:
    dst.close()
    src.close()
os.chmod(dst_path, 0o600)
print(f"[termux-ai-os] Backup verified: {dst_path} ({os.path.getsize(dst_path)} bytes)")
PY
