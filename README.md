# Termux AI OS

Android-hosted multi-agent AI management platform powered by **FastAPI**, **React + TypeScript + Vite**, and **SQLite**, designed to run inside **Termux** and provide a responsive web dashboard for managing independent AI agents.

> **Current Status:** Interactive Console upgrade, read-only public web research tools (`web_search`, `web_fetch`, `research_search`, `github_search`), bounded automatic tool-calling loop, Anthropic / OpenCode / Custom provider adapters, opt-in read-only inbound MCP server (`POST /mcp`), and Termux dev tooling (`pytest`, `mypy`, `ruff`) are implemented. See [docs/TERMUX_SETUP.md](docs/TERMUX_SETUP.md), [docs/OPENCODE_INTEGRATION.md](docs/OPENCODE_INTEGRATION.md), and [docs/CUSTOM_PROVIDER.md](docs/CUSTOM_PROVIDER.md).

---

## Repository Structure

```text
Termux AI OS/
├── AGENTS.md                  # Mandatory engineering rules
├── .skills/qa-skills/         # Testing guides for AI agents (Git submodule, optional; see docs/QA_ENGINEERING.md)
├── docs/                      # Architecture, DB, API, lifecycle, security, roadmap, testing
├── backend/                   # Python + FastAPI control plane
├── frontend/                  # React + TypeScript + Vite dashboard
└── scripts/dev/               # Local development & verification helpers
```

---

## Prerequisites

- **Python** 3.11+ (tested with 3.13)
- **Node.js** 20+ and **npm** 10+ (development and frontend production build only; not required on Android at runtime)

---

## Quick Start (Development)

### 1. Backend Setup (FastAPI)

```powershell
# From repository root
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # On Linux/Termux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env         # Optional; defaults work without a .env file
```

Run the backend dev server (loopback-only by default):

```powershell
uvicorn app.asgi:app --reload --host 127.0.0.1 --port 8000
```

Verify the health endpoints:
- `GET http://127.0.0.1:8000/api/v1/health`
- `GET http://127.0.0.1:8000/api/v1/health/live`

### 2. Frontend Setup (React + TypeScript + Vite)

In a second terminal:

```powershell
cd frontend
npm install
Copy-Item .env.example .env         # Optional; Vite proxies /api to 127.0.0.1:8000
npm run dev
```

Open `http://127.0.0.1:5173` in your browser. The dashboard automatically connects to `GET /api/v1/health` through the Vite dev proxy.

---

## Production Build Served by FastAPI

```powershell
cd frontend
npm run build                       # Outputs frontend/dist/

cd ..\backend
uvicorn app.asgi:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. FastAPI serves `frontend/dist/` for non-`/api/*` routes while preserving structured `404` JSON responses for unknown `/api/*` paths.

---

## Linting, Type Checking, Tests & Build

### Backend (inside `backend/` with `.venv` active)

```powershell
ruff check .
ruff format --check .
mypy app
pytest
```

### Frontend (inside `frontend/`)

```powershell
npm run lint
npm run typecheck
npm test
npm run build
```

### All-in-One Verification Script (from repository root)

```powershell
python scripts/dev/check.py
```

---

## Security Notes

- Default bind address is **`127.0.0.1`** (loopback only). Binding to a non-loopback address requires explicit opt-in (`TERMUX_AI_OS_ALLOW_NON_LOOPBACK=true`).
- Never place provider API keys or secrets in frontend code, browser storage, `VITE_*` variables, API responses, or logs.
- Never commit `.env` files or key material.

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md)
- [docs/API_SPECIFICATION.md](docs/API_SPECIFICATION.md)
- [docs/AGENT_LIFECYCLE.md](docs/AGENT_LIFECYCLE.md)
- [docs/SECURITY_DESIGN.md](docs/SECURITY_DESIGN.md)
- [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md)
- [docs/TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md)
- [docs/CHAT_INTERFACE.md](docs/CHAT_INTERFACE.md)
- [docs/WEBSOCKET_EVENTS.md](docs/WEBSOCKET_EVENTS.md)
- [docs/AGENT_TOOLS.md](docs/AGENT_TOOLS.md)
- [docs/WEB_RESEARCH_INTEGRATION.md](docs/WEB_RESEARCH_INTEGRATION.md)
- [docs/AGENT_CONFIGURATION.md](docs/AGENT_CONFIGURATION.md)
- [docs/TERMUX_SETUP.md](docs/TERMUX_SETUP.md)
- [docs/CHAT_INTERFACE_ASSESSMENT.md](docs/CHAT_INTERFACE_ASSESSMENT.md)
- [docs/CHAT_INTERFACE_IMPLEMENTATION_REPORT.md](docs/CHAT_INTERFACE_IMPLEMENTATION_REPORT.md)
- [docs/OPENCODE_INTEGRATION.md](docs/OPENCODE_INTEGRATION.md)
- [docs/CUSTOM_PROVIDER.md](docs/CUSTOM_PROVIDER.md)
- [docs/AGENT_CORE.md](docs/AGENT_CORE.md)
