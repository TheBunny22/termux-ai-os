# Android & Termux Production Deployment Guide

> **Verification Status:** Scripts, production static serving, SPA fallback, resource monitoring, and backup/restore are implemented and tested locally on Windows. **Installation and runtime on a physical Android/Termux device have NOT yet been executed.** Do not consider Android deployment production-verified until the checklist at the bottom passes on real hardware.

---

## 1. Prerequisites

- Android device running **Termux from F-Droid** (the Google Play build is deprecated and incompatible with current Python/OpenSSL packages).
- Optional: **Termux:API** (F-Droid) for `termux-wake-lock` / `termux-wake-unlock`.
- Development machine (PC/laptop) with Node.js 22.22+ or 24.15+ to build `frontend/dist/` for the first installation. Node.js is **not** required on Android at runtime; `upgrade.sh` installs it to build updates on the device, unless you use `--no-build`.

---

## 2. Build Frontend Production Bundle (No Vite at Runtime)

On your development machine:

```bash
cd frontend
npm ci
npm run build
```

Copy the compiled `frontend/dist/` directory into the Termux repository checkout (`~/termux-ai-os/frontend/dist/`). FastAPI serves `frontend/dist/` directly with SPA fallback for non-`/api/*` routes and structured JSON `404` responses for unknown `/api/*` paths.

---

## 3. Install on Termux (Production Dependencies Only)

```bash
chmod +x scripts/termux/*.sh
bash scripts/termux/setup.sh
```

What `setup.sh` does:
1. Installs Termux system packages (`python`, `libffi`, `openssl`, `pkg-config`, `clang`, `rust`) and creates `backend/.venv`.
2. Installs **only** `backend/requirements.txt` (pure-Python production deps; no `pytest`, `ruff`, `mypy`, or Vite).
3. Creates persistent storage under `~/.local/share/termux-ai-os/` (`chmod 700`):
   - `db/termux_ai_os.db` — SQLite WAL database
   - `secrets/master.key` — auto-generated 32-byte base64 AES-256-GCM vault key (`chmod 600`)
   - `plugins/`, `workspaces/agents/`, `mcp/`, `logs/`, `backups/`, `run/`
4. Copies `scripts/termux/.env.production.example` → `backend/.env` (`chmod 600`) **only if missing**. Existing `.env` files and user data are never overwritten.

---

## 4. Protected Environment Variables (`backend/.env`)

Defaults are hardened for loopback-only production operation:

```ini
TERMUX_AI_OS_ENV=production
TERMUX_AI_OS_HOST=127.0.0.1
TERMUX_AI_OS_PORT=8000
TERMUX_AI_OS_ALLOW_NON_LOOPBACK=false
TERMUX_AI_OS_SERVE_FRONTEND=true
TERMUX_AI_OS_COOKIE_SECURE=false
```

- Never store provider API keys in `.env` or frontend code — enter them through the dashboard (`Providers`) so they are encrypted in SQLite via `SecretVault`.
- Scheduled tasks run only while the backend runs. Keep the wake lock on, or Android may delay them.
- Keep permissions restricted: `chmod 600 backend/.env ~/.local/share/termux-ai-os/secrets/master.key`.
- `/api/docs` and `/api/openapi.json` are automatically disabled when `TERMUX_AI_OS_ENV=production`.

---

## 5. Startup & Graceful Shutdown

```bash
# Foreground
bash scripts/termux/start.sh

# Background daemon (writes PID to ~/.local/share/termux-ai-os/run/control-plane.pid)
bash scripts/termux/start.sh --daemon

# Graceful shutdown (SIGTERM, 15s wait, releases wake-lock)
bash scripts/termux/stop.sh
```

- Runs `uvicorn app.asgi:app --host "$HOST" --port "$PORT" --no-access-log --timeout-graceful-shutdown 15` (disables access logs so short-lived WebSocket tickets are never logged).
- Open `http://127.0.0.1:8000` on the Android browser. On first run with zero users, a one-time bootstrap token is printed to stdout/log.

### Safe Upgrades (Preserves User Data)

```bash
# Update the source (git pull, or copy it), then:
bash scripts/termux/upgrade.sh

# Or, if you built frontend/dist on another machine and copied it here:
bash scripts/termux/upgrade.sh --no-build
```

`upgrade.sh` first builds the dashboard while the old version keeps running; if the build fails, nothing is stopped or replaced. It then takes a verified SQLite backup, stops the server gracefully, swaps in the new `frontend/dist/`, refreshes runtime dependencies, and preserves `.env`, `db/`, `secrets/`, and `workspaces/`.

---

## 6. Backup & Restore

### CLI Scripts

```bash
# Create integrity-checked online SQLite backup (mode 0600)
bash scripts/termux/backup.sh

# Restore (server must be stopped; takes a pre-restore safety backup automatically)
bash scripts/termux/stop.sh
bash scripts/termux/restore.sh termux-ai-os-2026-12-21T00-00-00Z.db
bash scripts/termux/start.sh --daemon
```

### Dashboard UI / REST API

- `GET /api/v1/system/backups` (`settings:read`) — list verified `.db` backups.
- `POST /api/v1/system/backups` (`admin`, `settings:control`) — trigger online backup with `PRAGMA integrity_check`.
- `POST /api/v1/system/backups/{filename}/restore` (`admin`, `settings:control`) — automatically takes a `pre-restore-*.db` safety backup before restoring.

---

## 7. System Resource Monitoring

- `GET /api/v1/system/metrics` exposes live SQLite size, agent/run counts, disk usage (`shutil.disk_usage`), **host memory** (`/proc/meminfo` on Linux/Termux), **control-plane RSS** (`/proc/<pid>/status`), and **1-minute load average** (`os.getloadavg`).
- Non-Linux dev hosts safely return `null` for `/proc`-only metrics.

---

## 8. Network Access (Do NOT Expose Directly to the Public Internet)

### Default: Loopback Only (`127.0.0.1:8000`)
Safe default — reachable only from apps on the same Android device.

### Option A: Trusted Private Remote Access (Recommended)
Keep FastAPI bound to `127.0.0.1:8000` and access it privately via:
- **SSH port forwarding:**
  ```bash
  ssh -p 8022 -L 8000:127.0.0.1:8000 u0_aXXX@<phone-ip>
  ```
  Then open `http://127.0.0.1:8000` on your laptop.
- **Tailscale / WireGuard:** Route over your private tailnet/VPN interface and terminate HTTPS with a local reverse proxy (set `TERMUX_AI_OS_COOKIE_SECURE=true` once HTTPS is enabled).

### Option B: Trusted Home LAN Access (Explicit Opt-In)
Only on a trusted private Wi-Fi network:
1. Edit `backend/.env`:
   ```ini
   TERMUX_AI_OS_HOST=0.0.0.0
   TERMUX_AI_OS_ALLOW_NON_LOOPBACK=true
   ```
2. Restart: `bash scripts/termux/stop.sh && bash scripts/termux/start.sh --daemon`
3. Access `http://<phone-lan-ip>:8000`.
4. **Warning:** Plain HTTP over LAN exposes session cookies and traffic to anyone on the same Wi-Fi network. Prefer Option A (SSH/Tailscale/WireGuard with TLS). Never forward port `8000` on your router to the public internet.

---

## 9. On-Device Verification Checklist (Pending Physical Android Device)

- [ ] `bash scripts/termux/setup.sh` succeeds cleanly on F-Droid Termux (`aarch64`).
- [ ] `master.key`, `backend/.env`, and backups show mode `0600` (`ls -la`).
- [ ] `bash scripts/termux/start.sh --daemon` serves React UI on `http://127.0.0.1:8000` without Vite.
- [ ] `/system` displays real Android `/proc/meminfo` RAM and control-plane RSS values.
- [ ] Agent worker spawns, streams heartbeats, stops cleanly, and dies when parent exits.
- [ ] `bash scripts/termux/backup.sh` and `restore.sh` pass integrity checks without losing data.
- [ ] `bash scripts/termux/upgrade.sh` preserves `.env`, admin login, agents, and provider keys.
- [ ] `bash scripts/termux/stop.sh` shuts down cleanly within 15 s and releases wake-lock.
