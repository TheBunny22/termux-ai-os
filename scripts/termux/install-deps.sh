#!/usr/bin/env bash
set -euo pipefail

# Install Termux runtime dependencies ONLY (no Node.js, no dev tools).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/backend"
VENV_DIR="${BACKEND_DIR}/.venv"

if command -v pkg >/dev/null 2>&1; then
 echo "[termux-ai-os] Installing Termux system packages..."
 pkg update -y
 pkg install -y python python-cryptography libffi openssl pkg-config clang rust
else
 echo "[termux-ai-os] 'pkg' not found; skipping Termux system package install."
fi

if ! command -v python3 >/dev/null 2>&1; then
 echo "[termux-ai-os] ERROR: python3 is required." >&2
 exit 1
fi

# ponytail: use Termux's prebuilt python-cryptography via system-site-packages instead of building Rust/PyO3 from source.
if [ ! -x "${VENV_DIR}/bin/python" ] || ! grep -q "include-system-site-packages = true" "${VENV_DIR}/pyvenv.cfg" 2>/dev/null; then
 echo "[termux-ai-os] Creating Python virtual environment at ${VENV_DIR}..."
 rm -rf "${VENV_DIR}"
 python3 -m venv --system-site-packages "${VENV_DIR}"
fi

echo "[termux-ai-os] Installing production Python dependencies (requirements.txt only)..."
"${VENV_DIR}/bin/python" -m pip install --upgrade pip wheel
"${VENV_DIR}/bin/python" -m pip install --no-dev -r "${BACKEND_DIR}/requirements.txt" 2>/dev/null \
 || "${VENV_DIR}/bin/python" -m pip install -r "${BACKEND_DIR}/requirements.txt"

echo "[termux-ai-os] Dependency installation complete."
