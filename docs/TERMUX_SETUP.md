# Termux Setup & Development Tooling

Guide for installing, verifying, starting, and recovering **Termux AI OS** directly on Android/Termux (`aarch64`).

## 1. Environment Requirements

- **OS:** Android with Termux (tested on `aarch64`)
- **Python:** 3.11+ (tested on Python 3.14.11)
- **Node.js:** 22.22+ or 24.15+ (tested on Node v26.15.1)
- **Termux packages:** `python`, `python-cryptography`, `nodejs`, `ruff` (native `aarch64` binary)

> **Note:** `/usr/bin/env` does not exist on Termux. Invoke frontend tools via `node node_modules/<pkg>/...` instead of `node_modules/.bin/*`.

## 2. Backend Virtual Environment & Development Tools

`backend/.venv` is created with `--system-site-packages` so it reuses Termux's prebuilt `python-cryptography` package without compiling OpenSSL/Rust extensions.

Install runtime and development dependencies:

```bash
cd backend
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip install --only-binary=:all: "pytest>=8.3,<9.0" "pytest-asyncio>=0.24,<1.0" "mypy>=1.13,<2.0"
```

Because `ruff` does not publish Android/Termux wheels on PyPI, install the native Termux `aarch64` package instead:

```bash
pkg install -y ruff
```

Verify installed versions:

```bash
backend/.venv/bin/python -m pytest --version   # pytest 8.4.2
backend/.venv/bin/python -m mypy --version     # mypy 1.18.2 (compiled: no)
ruff --version                                 # ruff 0.17.8
```

## 3. Running Checks on Termux

Backend:

```bash
cd backend
.venv/bin/python -m pytest
ruff check .
.venv/bin/python -m mypy app
```

Frontend (bypassing `/usr/bin/env` shims):

```bash
cd frontend
node node_modules/eslint/bin/eslint.js --max-warnings=0 src
node node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build
```

## 4. Startup, Stop & Recovery

Before starting, confirm `frontend/dist` is built if serving the dashboard from FastAPI (`TERMUX_AI_OS_SERVE_FRONTEND=true`).

Start in background (daemon) mode:

```bash
bash scripts/termux/start.sh --daemon
```

Stop cleanly:

```bash
bash scripts/termux/stop.sh
```

Default endpoints & paths:
- Health check: `http://127.0.0.1:8000/api/v1/health`
- PID file: `${TERMUX_AI_OS_DATA_DIR:-~/.local/share/termux-ai-os}/run/control-plane.pid`
- Logs: `${TERMUX_AI_OS_DATA_DIR:-~/.local/share/termux-ai-os}/logs/control-plane.log`
- SQLite DB: `${TERMUX_AI_OS_DATA_DIR:-~/.local/share/termux-ai-os}/db/termux_ai_os.db`

> On startup, `RunService.reconcile_orphaned_runs()` automatically marks any stale `queued`/`running` runs left by an abrupt process exit as `failed` with `error_code = CONTROL_PLANE_RESTART`.

## 5. Common Termux Troubleshooting

| Issue | Cause | Fix |
|---|---|---|
| `node_modules/.bin/eslint: /usr/bin/env: bad interpreter` | `/usr/bin/env` absent on Termux | Run `node node_modules/eslint/bin/eslint.js ...` |
| `No matching distribution found for ruff` | No Android wheel on PyPI | Run `pkg install -y ruff` |
| `LocalStorage` undefined error in Vitest on Node 26 | Node 26 exposes stub `localStorage` without `--localstorage-file` | Handled by in-memory shim in `frontend/src/test/setup.ts` |
| Stale PID prevents startup | Process killed with SIGKILL | Run `bash scripts/termux/stop.sh` to verify and clear stale PID |
| `opencode` binary not found | OpenCode CLI is not installed on this Termux host (not in Termux `pkg` repos) | Run `opencode serve` on a compatible host/PC and connect via **Providers → OpenCode** over a private VPN/HTTPS (see [OPENCODE_INTEGRATION.md](OPENCODE_INTEGRATION.md)) |
| Empty `TERMUX_AI_OS_DATA_DIR=` in `backend/.env` | Pydantic parses `""` as `Path(".")` (`backend/db/termux_ai_os.db`), whereas `start.sh` uses `~/.local/share/termux-ai-os` for PID/logs | Active server data/keys remain in `backend/db/termux_ai_os.db` and `backend/secrets/master.key`. Do **not** blindly change `TERMUX_AI_OS_DATA_DIR` without backing up and migrating `db/` + `secrets/` together |

## Related Documentation

- [ANDROID_TERMUX_DEPLOYMENT.md](ANDROID_TERMUX_DEPLOYMENT.md)
- [TESTING_STRATEGY.md](TESTING_STRATEGY.md)
- [AGENT_TOOLS.md](AGENT_TOOLS.md)
- [WEB_RESEARCH_INTEGRATION.md](WEB_RESEARCH_INTEGRATION.md)
- [OPENCODE_INTEGRATION.md](OPENCODE_INTEGRATION.md)
- [CUSTOM_PROVIDER.md](CUSTOM_PROVIDER.md)
