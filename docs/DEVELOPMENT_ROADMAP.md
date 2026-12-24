# Termux AI OS — Development Roadmap

> **Status:** Milestone M0 Complete (Documentation & Design Baseline)  
> **Rule:** Implement **one milestone at a time** (`AGENTS.md` Rule 16). Do not silently start future milestones.

---

## 1. Milestone Sequence Overview

```mermaid
flowchart LR
    M0["M0: Architecture & Docs"] --> M1["M1: Backend Core, Security & SQLite"]
    M1 --> M2["M2: Services, REST & JSON-RPC"]
    M2 --> M3["M3: Frontend Shell & Auth UI"]
    M2 --> M4["M4: Provider Gateway & Vault"]
    M3 --> M5["M5: Agent Runtime & Supervisor"]
    M4 --> M5
    M5 --> M6["M6: WS Streaming, Console & Logs"]
    M6 --> M7["M7: Tools, Plugins & MCP"]
    M7 --> M8["M8: Monitoring, Settings & Hardening"]
    M8 --> M9["M9: Termux Packaging & E2E"]
    M9 --> M10["M10: Local llama.cpp (Later)"]
    M9 --> M11["M11: Control Center, read only"]
    M11 --> M12["M12: Control Center, changes with approval"]
```

---

## 2. Detailed Milestones & Acceptance Criteria

### M0 — Architecture, Design & Documentation Baseline *(Current)*
- **Deliverables:**
  - `AGENTS.md` (completed)
  - `docs/ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`, `AGENT_LIFECYCLE.md`, `SECURITY_DESIGN.md`, `DEVELOPMENT_ROADMAP.md`, `TESTING_STRATEGY.md`
- **Acceptance Criteria:**
  - All 7 design docs created, internally consistent, covering architecture, DB, APIs, lifecycle, security, roadmap, and testing.
  - Zero application code implemented prematurely.

---

### M1 — Repository Scaffolding, Config, Security Primitives, Auth & SQLite Foundation
- **Scope:**
  - `backend/` package structure (`pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `ruff`/`mypy`/`pytest` config).
  - Typed Pydantic settings (`app/config.py`) with loopback-only defaults and `$TERMUX_AI_OS_DATA_DIR` setup.
  - SQLite connection manager (WAL, foreign keys, write lock) + migration runner + `0001_initial.sql` (all 18 tables).
  - Security primitives: `passwords.py`, `tokens.py`, `vault.py`, `rbac.py`, `csrf.py`, `path_guard.py`, `url_guard.py`, `redaction.py`.
  - Auth endpoints (`/health/live`, `/health/ready`, `/auth/setup-status`, `/auth/setup`, `/auth/login`, `/auth/logout`, `/auth/me`, `/auth/change-password`, `/auth/sessions`, `/auth/tokens`).
  - CLI bootstrap command (`python -m app.cli`) to generate bootstrap token / run migrations.
  - Update `.gitignore` for data dirs, secrets, venvs, builds.
- **Acceptance Criteria:**
  - Migrations apply cleanly from empty DB and verify checksums.
  - Setup endpoint refuses requests without bootstrap token or after first admin exists.
  - Password hashing, session cookies (`HttpOnly`, `SameSite=Strict`), CSRF, lockout, RBAC, vault encryption, path guard, URL guard, and redaction all have passing unit + security tests.
  - Zero secrets logged or returned.

---

### M2 — Core Services, REST API, JSON-RPC 2.0 & EventBus Baseline
- **Scope:**
  - Repositories for agents, providers (metadata), logs, audit, settings, tools.
  - Internal services (`AgentService`, `ProviderService`, `LogService`, `AuditService`, `SettingsService`, `SystemService`, `EventBus`).
  - REST routers for `/agents` (CRUD + permissions), `/providers` (metadata + secret write/delete), `/logs`, `/audit`, `/settings`, `/system/info`, `/system/overview`.
  - JSON-RPC 2.0 dispatcher (`POST /api/v1/rpc`) with batch cap (20) calling the **exact same services**.
  - Unified error handler & security headers middleware + request ID correlation.
- **Acceptance Criteria:**
  - REST and JSON-RPC produce identical results and enforce identical RBAC/validation for overlapping operations.
  - Provider secret endpoints store encrypted ciphertext in `provider_secrets` and never return keys.
  - Audit trail records privileged mutations and denied requests.

---

### M3 — Frontend Shell, Auth Flow & Four-State UI Design System
- **Scope:**
  - `frontend/` scaffold (React, TypeScript strict mode, Vite, ESLint, Vitest + Testing Library).
  - Mobile-first responsive shell (`AppShell`, sidebar/drawer, top bar, bottom nav on mobile).
  - Shared UI primitives + mandatory `LoadingState`, `EmptyState`, `ErrorState` components + `AsyncState<T>` pattern.
  - Typed HTTP (`http.ts`) and JSON-RPC (`rpc.ts`) clients (memory-only CSRF token; zero browser storage secrets).
  - Auth flow (first-run setup, login, logout, session expiry redirect).
  - **Overview** dashboard wired to `/system/overview` and agent creation/list views wired to M2 endpoints.
  - FastAPI SPA static serving of `frontend/dist/` with traversal guard.
- **Acceptance Criteria:**
  - Every view explicitly implements loading, empty, success, and error states.
  - `npm run build` succeeds and FastAPI serves the built SPA on `127.0.0.1:8000` (non-`/api` fallback, real 404 on unknown `/api/*`).
  - Zero API keys or auth tokens in `localStorage`, `sessionStorage`, IndexedDB, or `VITE_*`.

---

### M4 — Provider Gateway & Credential Vault Verification
- **Scope:**
  - `ProviderAdapter` interface + normalized DTOs.
  - Adapters for **OpenAI**, **Google Gemini**, **OpenRouter**, and **DeepSeek** (using `httpx` async client, SSRF guard, timeouts, sanitized errors, streaming support).
  - Placeholder slot for `llamacpp` marked `"planned"`.
  - Wire `/providers/{id}/test` and `/providers/{id}/models`.
  - **Provider Manager** UI (`/providers`): add/edit provider, rotate/delete key (write-only input), connection test, model list preview.
- **Acceptance Criteria:**
  - Mock-based contract tests verify all 4 active adapters (success, streaming, auth failure, rate limit, timeout, secret redaction).
  - Provider Manager UI handles all 4 UI states and never displays stored key values.

---

### M5 — Agent Registry, Process Supervisor, IPC Worker & Lifecycle Monitoring
- **Scope:**
  - NDJSON IPC protocol (`runtime/protocol.py`), `ProcessHandle`, `Supervisor`, `Broker`, and standalone `python -m app.runtime.worker`.
  - Lifecycle transitions (`created`, `starting`, `running`, `stopping`, `stopped`, `restarting`, `crashed`, `error`, `disabled`), `desired_state` reconciliation, heartbeats, restart policies, exponential backoff, kill escalation, orphan cleanup.
  - Wire `/agents/{id}/start`, `/stop`, `/restart`, `/disable`, `/enable`, `/processes`.
  - **Agent Manager** (`/agents`), **Agent Details** (`/agents/:agentId`), and **Agent Creation** (`/agents/new`) UIs.
- **Acceptance Criteria:**
  - Independent worker processes start with scrubbed env (verified zero keys in worker env) and restricted cwd.
  - Simulated crash triggers backoff restart up to `max_restarts`, then transitions to `error`.
  - Clean stop/restart transitions cleanly and terminates stubborn processes.
  - Control-plane restart marks orphaned processes `crashed` and reconciles `desired_state=running`.

---

### M6 — WebSocket Streaming, Interactive Console & Logs/Events Views
- **Scope:**
  - WebSocket endpoint (`/api/v1/ws`), single-use ticket endpoint (`/api/v1/auth/ws-ticket`), Origin check, RBAC channel gating, bounded outbound queue, heartbeat ping/pong, session-revocation disconnect.
  - `RunService` integrating brokered streaming LLM calls from worker subprocesses, run cancellation, usage tracking, message persistence.
  - Reconnecting frontend WebSocket client (`api/ws.ts`).
  - **Interactive Console** (`/console`, `/agents/:agentId/console`) and **Logs and Events** (`/logs`, including Audit tab for `admin`).
- **Acceptance Criteria:**
  - Real-time streamed tokens and lifecycle changes appear live in the dashboard without polling.
  - Cooperative run cancellation stops active execution cleanly.
  - Unauthorized WS connections close with `4401`; non-admin cannot subscribe to `audit`.
  - Slow consumer is disconnected cleanly without unbounded memory growth.

---

### M7 — Tool Registry, Built-in Sandboxed Tools, Python Plugins & MCP Manager
- **Scope:**
  - Unified `ToolRegistry` + `ToolExecutor` (JSON Schema validation, global + per-agent default-deny permission checks, timeouts, output caps, cancellation).
  - Safe built-in workspace tools (`workspace.list_files`, `workspace.read_file`, `workspace.write_file`, `workspace.search_text`, `time.now`).
  - Python plugin manifest validator, SHA-256 hash verification, discovery/enable/disable/reload.
  - MCP client (`stdio` with executable allowlist/scrubbed env/cwd & `http` with SSRF guard), server manager, tool sync.
  - Agent worker tool-calling loop brokered via IPC (`tool.invoke` -> `tool.result`).
  - **Plugin Manager** (`/plugins`) and **MCP Manager** (`/mcp`) UIs (with explicit trust warning for Python plugins).
- **Acceptance Criteria:**
  - Agents cannot invoke disabled tools or tools without explicit `agent_permissions`.
  - Workspace path traversal and symlink escapes fail closed.
  - Tampered plugin files fail to load until re-approved by `admin`.
  - No unrestricted shell/terminal tool exists anywhere.

---

### M8 — System Monitoring, Settings/Security Hardening & Backup/Restore
- **Scope:**
  - Background metrics sampler writing bounded `metrics_snapshots` (gracefully handling restricted Android `/proc`).
  - Rotating JSONL log files + DB retention pruning job.
  - Online SQLite backup endpoint (`POST /api/v1/system/backups`) and CLI restore command.
  - **System Monitoring** (`/system`) and **Settings and Security** (`/settings`) UIs (active sessions, API tokens, password rotation, settings, backups, audit overview).
  - Full security audit pass using `.opencode/agents/security-reviewer.md` and code review using `.opencode/agents/reviewer.md`.
- **Acceptance Criteria:**
  - System metrics render cleanly even when CPU/RAM fields return `null`.
  - Backups pass `PRAGMA integrity_check`.
  - Zero open Critical/High reviewer or security findings.

---

### M9 — Android/Termux Packaging, Deployment Scripts & End-to-End Verification
- **Scope:**
  - `scripts/termux/install.sh` (using Termux packages for `python`, `python-cryptography`, etc.), `run.sh`, `backup.sh`, `wake-lock.md`.
  - Optional `termux-services` (runit) service definition docs.
  - Deployment & troubleshooting guide in `/docs`.
  - Smoke/E2E verification checklist executed on actual Termux/Android environment *(requires explicit user approval before deploying to device per `AGENTS.md` Rule 15)*.
- **Acceptance Criteria:**
  - Clean installation and startup on Android/Termux serving prebuilt `frontend/dist/` over `127.0.0.1:8000` with no Node.js required on device.
  - Verified wake-lock/restart recovery behavior and documented memory footprint.

---

### M10 — Local `llama.cpp` Provider Adapter *(Later Milestone)*
- **Scope:**
  - Implement `llamacpp_adapter.py` supporting OpenAI-compatible local `llama-server` endpoint with explicit loopback SSRF exception, model detection, timeout tuning for mobile inference, and thermal/memory guidance.
- **Acceptance Criteria:**
  - Existing agents can switch to `llamacpp` without changes to services, DB schema, or worker IPC.

---

### M11 — Control Center, Read Only *(Built; not yet tried with a real model)*
- **Scope:** a protected system agent for administrators, eight read tools, its skill, and the Control page.
- **Acceptance criteria and results:** [SYSTEM_CONTROL_CENTER_PLAN.md](SYSTEM_CONTROL_CENTER_PLAN.md), section 8.

---

### M12 — Control Center, Changes with Approval *(Built; not yet tried with a real model)*
- **Scope:** the system agent proposes changes, an administrator approves or refuses each one on a card, and most can be undone.
- **Acceptance criteria and results:** [SYSTEM_CONTROL_CENTER_PLAN.md](SYSTEM_CONTROL_CENTER_PLAN.md), section 9. M13 to M15 are still proposals.

---

## 3. Definition of Done (Every Milestone)

1. Only the assigned milestone's scope is implemented.
2. Docs in `/docs` updated for any changed contract, schema, or setup step.
3. Unit, integration, and applicable security tests written and actually run.
4. Linting, type checks, tests, and production builds executed with honest pass/fail output.
5. Completion report provided using the 6-section format in `AGENTS.md` Section 7.
