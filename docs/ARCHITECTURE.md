# Termux AI OS — System Architecture

> **Status:** Milestone M0 (Architecture & Planning Baseline — No application code implemented yet)  
> **Scope:** Authoritative architectural blueprint for the Android-hosted multi-agent AI management platform.

---

## 1. Executive Summary

**Termux AI OS** is an Android-hosted multi-agent AI management platform running inside **Termux** and controlled through a responsive web dashboard. Users can create, configure, launch, stop, restart, monitor, and communicate with multiple independent AI agent processes through a single hardened FastAPI control plane that also serves the compiled React production build.

### Architectural Principles

1. **Control-plane independence:** The control plane (API, persistence, auth, supervision, dashboard) is completely decoupled from any specific agent reasoning framework or model SDK.
2. **Interchangeable provider adapters:** OpenAI, Google Gemini, OpenRouter, DeepSeek, and future local `llama.cpp` sit behind a single typed `ProviderAdapter` contract.
3. **Single source of business logic:** REST, JSON-RPC 2.0, and WebSocket handlers are thin transport adapters delegating to the same internal service layer.
4. **Independent agent processes:** Every running agent operates as an isolated OS subprocess managed by a dedicated supervisor with heartbeat monitoring, restart policies, and restricted working directories.
5. **Backend-only secrets:** Provider API keys, signing/encryption keys, and tokens never enter frontend code, browser storage, `VITE_*` variables, API responses, or logs.
6. **No unrestricted terminal:** Agents and dashboard APIs cannot execute arbitrary shell commands. All actions pass through registered tools, explicit permission grants, canonicalized workspace boundaries, and execution limits.
7. **Termux-first pragmatism:** Pure-Python and low-overhead dependencies, loopback-only defaults, SQLite WAL storage under `$HOME`, and bounded memory/CPU/log footprints suited for Android devices.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    User["User Browser (Mobile / Desktop)"]

    subgraph ControlPlane["FastAPI Control Plane (127.0.0.1:8000)"]
        Static["SPA Static Assets (frontend/dist)"]
        REST["REST API (/api/v1/*)"]
        RPC["JSON-RPC 2.0 (/api/v1/rpc)"]
        WS["WebSocket Gateway (/api/v1/ws)"]
        Auth["Auth, RBAC & CSRF Middleware"]
        Services["Internal Services Layer (Single Source of Truth)"]
        EventBus["In-Process Async EventBus"]
        DB[("SQLite Database (WAL) + Repositories")]
        Vault["Encrypted Secret Vault"]
        Gateway["Provider Gateway (Adapter Registry)"]
        Tools["Unified Tool Registry"]
        Supervisor["Process Supervisor & Agent Registry"]
    end

    subgraph Runtime["Isolated Agent Subprocesses"]
        A1["Agent Worker Process A (NDJSON IPC)"]
        A2["Agent Worker Process B (NDJSON IPC)"]
    end

    subgraph Ext["External Providers & Extensions"]
        OAI["OpenAI API"]
        GEM["Google Gemini API"]
        OR["OpenRouter API"]
        DS["DeepSeek API"]
        LLAMA["Local llama.cpp (Later: M10)"]
        Plugins["Approved Python Plugins"]
        MCP["MCP Servers (stdio / HTTP)"]
    end

    User -->|"HTTPS / HTTP"| Static
    User -->|"REST / JSON-RPC"| Auth
    User -->|"WS (Cookie or Ticket)"| WS
    Auth --> REST
    Auth --> RPC
    REST --> Services
    RPC --> Services
    WS --> EventBus
    WS --> Services
    Services --> DB
    Services --> EventBus
    Services --> Vault
    Services --> Gateway
    Services --> Tools
    Services --> Supervisor
    Supervisor <-->|"stdin/stdout NDJSON"| A1
    Supervisor <-->|"stdin/stdout NDJSON"| A2
    A1 -.->|"Model/Tool Requests via IPC"| Supervisor
    A2 -.->|"Model/Tool Requests via IPC"| Supervisor
    Gateway --> OAI
    Gateway --> GEM
    Gateway --> OR
    Gateway --> DS
    Gateway -.-> LLAMA
    Tools --> Plugins
    Tools --> MCP
```

> **Key Security Property:** Agent worker processes **never** receive raw provider API keys. When an agent needs an LLM completion or a tool call, it emits a typed IPC request to the supervisor, which brokers the call through the **Provider Gateway** or **Tool Registry** after checking agent permissions and execution budgets. This keeps credentials strictly inside the control plane process.

---

## 3. Complete Project Structure

```text
Termux AI OS/
├── AGENTS.md                        # Mandatory engineering rules
├── opencode.jsonc                   # Instruction wiring & shell permissions
├── .agents/
│   └── rules/
│       └── development.md           # Supplementary agent dev guidelines
├── .opencode/
│   └── agents/
│       ├── reviewer.md              # Read-only code reviewer definition
│       └── security-reviewer.md     # Read-only security auditor definition
├── docs/
│   ├── ARCHITECTURE.md              # This document
│   ├── DATABASE_DESIGN.md           # SQLite schema, ER diagram, migrations
│   ├── API_SPECIFICATION.md         # REST, JSON-RPC 2.0, WebSocket contracts
│   ├── AGENT_LIFECYCLE.md           # Process supervision, IPC, state machine
│   ├── SECURITY_DESIGN.md           # Threat model, auth, vault, sandboxing
│   ├── DEVELOPMENT_ROADMAP.md       # Scoped milestones & acceptance criteria
│   └── TESTING_STRATEGY.md          # Unit, integration, security, UI, Termux tests
├── backend/
│   ├── pyproject.toml               # Python project metadata, ruff/mypy/pytest config
│   ├── requirements.txt             # Pinned runtime dependencies (Termux-compatible)
│   ├── requirements-dev.txt         # Linting, typing, and test dependencies
│   ├── app/
│   │   ├── main.py                  # FastAPI factory, lifespan, SPA static mount
│   │   ├── config.py                # Typed Pydantic Settings (env-driven)
│   │   ├── cli.py                   # Bootstrap admin, DB migrate, backup, health commands
│   │   ├── domain/                  # Framework-independent enums, entities, errors
│   │   │   ├── enums.py
│   │   │   ├── errors.py
│   │   │   ├── models.py
│   │   │   └── interfaces.py        # Protocols for repos, providers, tools, runtime
│   │   ├── schemas/                 # Pydantic v2 request/response/event DTOs
│   │   │   ├── auth.py
│   │   │   ├── agents.py
│   │   │   ├── providers.py
│   │   │   ├── plugins.py
│   │   │   ├── mcp.py
│   │   │   ├── tools.py
│   │   │   ├── logs.py
│   │   │   ├── system.py
│   │   │   ├── rpc.py
│   │   │   └── ws.py
│   │   ├── db/
│   │   │   ├── connection.py        # SQLite connection factory, WAL/PRAGMAs
│   │   │   ├── migrator.py          # Versioned SQL migration runner
│   │   │   ├── migrations/          # 0001_initial.sql, 0002_*.sql, ...
│   │   │   └── repositories/        # Isolated data-access classes per aggregate
│   │   │       ├── users.py
│   │   │       ├── auth.py
│   │   │       ├── agents.py
│   │   │       ├── processes.py
│   │   │       ├── runs.py
│   │   │       ├── providers.py
│   │   │       ├── plugins.py
│   │   │       ├── mcp.py
│   │   │       ├── tools.py
│   │   │       ├── logs.py
│   │   │       ├── audit.py
│   │   │       └── settings.py
│   │   ├── security/
│   │   │   ├── passwords.py         # Password hashing & verification
│   │   │   ├── tokens.py            # CSPRNG token generation & SHA-256 hashing
│   │   │   ├── vault.py             # Authenticated encryption for provider secrets
│   │   │   ├── rbac.py              # Role & scope authorization policies
│   │   │   ├── csrf.py              # CSRF validation for cookie-auth requests
│   │   │   ├── path_guard.py        # Canonical workspace containment (anti-traversal)
│   │   │   ├── url_guard.py         # Outbound URL validation & SSRF protection
│   │   │   └── redaction.py         # Secret scrubbing for logs and errors
│   │   ├── events/
│   │   │   └── bus.py               # Bounded async pub/sub EventBus
│   │   ├── providers/
│   │   │   ├── base.py              # ProviderAdapter ABC + normalized DTOs
│   │   │   ├── registry.py          # Adapter lookup & factory
│   │   │   ├── openai_adapter.py
│   │   │   ├── gemini_adapter.py
│   │   │   ├── openrouter_adapter.py
│   │   │   ├── deepseek_adapter.py
│   │   │   └── llamacpp_adapter.py  # Stub/interface reserved for Milestone M10
│   │   ├── tools/
│   │   │   ├── base.py              # RegisteredTool contract & execution context
│   │   │   ├── registry.py          # Unified tool registry (builtin + plugin + mcp)
│   │   │   ├── executor.py          # Permission check, timeout, output cap, cancel
│   │   │   └── builtins/            # Safe built-in workspace/utility tools
│   │   ├── plugins/
│   │   │   ├── manifest.py          # Plugin manifest schema & validator
│   │   │   ├── loader.py            # Safe discovery, hash verification, enable/disable
│   │   │   └── host.py              # Controlled plugin invocation wrapper
│   │   ├── skills/                  # Bundled SKILL.md folders (see AGENT_SKILLS.md)
│   │   ├── mcp/
│   │   │   ├── client.py            # MCP protocol client (stdio & HTTP transports)
│   │   │   ├── manager.py           # Server lifecycle, tool sync, health tracking
│   │   │   └── validator.py         # Allowlist & SSRF checks for MCP configs
│   │   ├── runtime/
│   │   │   ├── protocol.py          # NDJSON IPC message schemas & framing
│   │   │   ├── supervisor.py        # Process supervisor, backoff, reconciliation
│   │   │   ├── process_handle.py    # OS subprocess wrapper, env scrub, kill tree
│   │   │   ├── broker.py            # Handles worker LLM/tool IPC requests securely
│   │   │   └── worker.py            # Standalone entrypoint: python -m app.runtime.worker
│   │   ├── services/                # Single source of business logic
│   │   │   ├── auth_service.py
│   │   │   ├── agent_service.py
│   │   │   ├── run_service.py
│   │   │   ├── provider_service.py
│   │   │   ├── plugin_service.py
│   │   │   ├── mcp_service.py
│   │   │   ├── tool_service.py
│   │   │   ├── log_service.py
│   │   │   ├── audit_service.py
│   │   │   ├── system_service.py
│   │   │   └── settings_service.py
│   │   └── api/                     # Thin transport layer only
│   │       ├── dependencies.py      # Auth, RBAC, CSRF, request_id injection
│   │       ├── error_handlers.py    # Unified domain-error -> HTTP/RPC mapping
│   │       ├── rest/                # FastAPI routers per resource
│   │       ├── rpc/                 # JSON-RPC 2.0 dispatcher & method registry
│   │       └── ws/                  # WebSocket endpoint, tickets, connection hub
│   └── tests/
│       ├── conftest.py
│       ├── unit/
│       ├── integration/
│       └── security/
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts               # Dev proxy to FastAPI; prod build -> dist/
│   ├── eslint.config.js
│   ├── public/
│   └── src/
│       ├── main.tsx
│       ├── App.tsx                  # Router + AuthProvider + ThemeProvider
│       ├── index.css                # Design tokens & responsive styles
│       ├── types/                   # Strict TypeScript interfaces mirroring API DTOs
│       ├── api/
│       │   ├── http.ts              # Typed REST client with CSRF & error parsing
│       │   ├── rpc.ts               # Typed JSON-RPC 2.0 client
│       │   ├── ws.ts                # Reconnecting WebSocket client + ticket auth
│       │   └── modules/             # Resource API modules
│       ├── hooks/                   # useAsyncResource, useWebSocketEvent, useAuth
│       ├── components/
│       │   ├── layout/              # Responsive AppShell, Sidebar, TopBar, BottomNav
│       │   ├── ui/                  # Button, Card, Badge, Modal, Table, Toast
│       │   └── states/              # LoadingState, EmptyState, ErrorState
│       ├── features/                # One self-contained module per dashboard view
│       │   ├── auth/
│       │   ├── overview/
│       │   ├── agents/              # Agent Manager, Details, Creation
│       │   ├── providers/
│       │   ├── plugins/
│       │   ├── mcp/
│       │   ├── console/
│       │   ├── logs/
│       │   ├── system/
│       │   └── settings/
│       └── test/                    # Vitest + React Testing Library specs
└── scripts/
    ├── termux/
    │   ├── install.sh               # Dependency setup inside Termux (M9)
    │   ├── run.sh                   # Foreground/supervised start script (M9)
    │   ├── backup.sh                # SQLite safe backup script (M9)
    │   └── wake-lock.md             # Termux wake-lock & Android battery guidance
    └── dev/
        └── check.py                 # Convenience wrapper for lint/type/test/build
```

---

## 4. Backend Layering Rules

Strict inward dependency direction:

```text
api/ (REST, JSON-RPC, WS)
   └──► services/ (orchestration, authz checks, transactions, events, audit)
           ├──► domain/ & schemas/ (pure types, errors, protocols)
           ├──► db/repositories/ (SQLite access only)
           ├──► security/ (vault, RBAC, guards, redaction)
           ├──► providers/ (adapter gateway)
           ├──► tools/ , plugins/ , mcp/ (tool execution plane)
           └──► runtime/ (process supervisor & IPC broker)
```

- `api/` handlers must **never** import `db/repositories/` directly or execute SQL.
- `services/` must **never** depend on FastAPI `Request`/`Response` or WebSocket objects.
- `providers/` must **never** read from the database or expose raw API keys outside the outbound HTTP client call.
- `runtime/worker.py` must **never** import `db/`, `security/vault.py`, or `api/`. It communicates strictly over typed NDJSON IPC messages.

---

## 5. Frontend Architecture & Dashboard Modules

### Design Goals
- **Mobile-first responsive layout:** Usable on Android phone screens inside Chrome/Termux WebView as well as desktop browsers (collapsible sidebar on desktop, drawer/bottom navigation on narrow viewports).
- **Mandatory four states:** Every data-driven module explicitly renders **Loading**, **Empty**, **Success**, and **Error** (with retry action) using shared state components and a typed `AsyncState<T>` union.
- **No secrets in browser:** Session authentication uses an `HttpOnly`, `SameSite=Strict` cookie (plus CSRF header on mutations). No API keys or bearer tokens are stored in `localStorage`, `sessionStorage`, IndexedDB, JS-accessible cookies, or `VITE_*` env vars.
- **Production serving by FastAPI:** `vite build` outputs to `frontend/dist/`. FastAPI serves `/assets/*` with long-cache headers and falls back unknown non-`/api/*` GET routes to `index.html` (with strict path-traversal rejection and no fallback for `/api/*` 404s).

### The 11 Dashboard Modules

| # | Module | Route | Primary Data / Actions | Live WS Channels |
|---|--------|-------|------------------------|------------------|
| 1 | **Overview** | `/` | System health summary, agent status counts, active runs, recent alerts, quick actions | `overview`, `system.metrics` |
| 2 | **Agent Manager** | `/agents` | Search/filter agent list, status badges, bulk-safe start/stop/restart/disable actions | `agents` |
| 3 | **Agent Details** | `/agents/:agentId` | Config editor, lifecycle timeline, PID/heartbeat/resource stats, permission grants, process history | `agent:<id>` |
| 4 | **Agent Creation** | `/agents/new` | Guided validated form (identity, provider & model, system prompt, restart policy, tool permissions) | — |
| 5 | **Provider Manager** | `/providers` | Manage OpenAI, Gemini, OpenRouter, DeepSeek (+ future `llama.cpp` status), rotate/delete encrypted keys, test connection, list models | — |
| 6 | **Plugin Manager** | `/plugins` | Discover plugins, inspect manifest/hash/permissions, enable/disable/reload, view load errors | `logs` (filtered) |
| 7 | **MCP Manager** | `/mcp` | Add/edit/remove MCP servers (`stdio`/`http`), connect/disconnect, sync tools, inspect tool schemas | `logs` (filtered) |
| 8 | **Interactive Console** | `/console`, `/agents/:agentId/console` | Select agent, send prompts, stream token/tool events, cancel running execution, view conversation history | `run:<id>`, `agent:<id>` |
| 9 | **Logs and Events** | `/logs` | Filterable structured system & agent logs + audit tab (level, category, agent, time range, search) | `logs`, `audit` |
| 10 | **System Monitoring** | `/system` | CPU, RAM, disk, uptime, SQLite size, process table, historical sparklines, Termux environment indicators | `system.metrics` |
| 11 | **Settings and Security** | `/settings` | Runtime settings, password change, active sessions, scoped API tokens (create once/revoke), audit overview, backup trigger | — |

---

## 6. Runtime Data Directory Layout

All mutable state lives outside the repository under `TERMUX_AI_OS_DATA_DIR` (default: `$HOME/.local/share/termux-ai-os/`):

```text
$TERMUX_AI_OS_DATA_DIR/
├── db/
│   └── termux_ai_os.db              # SQLite database (WAL: .db-wal, .db-shm)
├── secrets/
│   └── master.key                   # Optional 0600 key file if env var not provided
├── workspaces/
│   └── agents/
│       └── <agent_id>/              # Isolated per-agent working directory
├── logs/
│   ├── system/                      # Rotating JSONL control-plane logs
│   └── agents/
│       └── <agent_id>/              # Rotating per-agent stdout/stderr/runtime logs
├── plugins/                         # Local Python plugin packages
├── skills/                          # User-added SKILL.md folders (read, never executed)
└── backups/                         # Verified SQLite backup snapshots
```

---

## 7. Provider Gateway Architecture

All model providers implement one common interface:

- `provider_type`: `"openai" | "gemini" | "openrouter" | "deepseek" | "llamacpp"`
- `validate_config(config)` — validates base URL (via SSRF guard) and adapter options.
- `list_models(config, api_key)` — returns normalized `ModelInfo[]`.
- `test_connection(config, api_key)` — minimal authenticated probe returning latency and status (never returning raw error payloads containing secrets).
- `complete(request, config, api_key)` — single-shot completion returning normalized `CompletionResponse` (text, tool calls, token usage, finish reason).
- `stream(request, config, api_key)` — async iterator of normalized `StreamChunk` events (`text_delta`, `tool_call_delta`, `usage`, `done`, `error`).

**Local `llama.cpp` (M10):** Reserved as a registered adapter slot with status `"planned"` in UI metadata so adding it later requires zero changes to services, database schemas, or agent workers.

---

## 8. Android / Termux Compatibility Concerns

| Concern | Impact | Architectural Mitigation |
|---------|--------|--------------------------|
| **Background killing / Doze mode** | Android LMK or Doze may kill FastAPI or agent subprocesses | Document `termux-wake-lock` + battery optimization exemption; persist `desired_state` in SQLite so supervisor reconciles cleanly after restart; mark orphaned PIDs `crashed` on startup |
| **No desktop OS keyring (`libsecret`)** | Standard keyring libraries fail in headless Termux | Support `TERMUX_AI_OS_MASTER_KEY` env var first; fall back to `0600` key file in `$TERMUX_AI_OS_DATA_DIR/secrets/` inside Termux private storage |
| **Native C/Rust wheel build failures** | Packages like `argon2-cffi`, `cryptography`, `psutil`, or `numpy` may fail to compile via pip on `aarch64` | Prefer stdlib/pure-Python (`sqlite3`, `hashlib.scrypt`, `httpx`, `/proc` readers with `psutil` optional); use Termux `pkg install python-cryptography` in `scripts/termux/install.sh` |
| **Limited RAM & thermal throttling** | Too many agent workers or unbounded logs can trigger OOM killer | Default `max_running_agents` soft cap (e.g., 4), bounded IPC/WS queues, log rotation (e.g., 5 MB x 3 files per agent), lightweight worker footprint (no LLM SDK loaded inside worker) |
| **Shared storage (`/sdcard`) restrictions** | Android FUSE/FAT storage breaks POSIX permissions, symlinks, and SQLite WAL locking | Default data directory strictly inside Termux `$HOME` (internal app storage); reject workspace paths outside allowed root |
| **No `systemd` or `supervisord` by default** | Process management differs from standard Linux servers | Control plane manages agent workers directly; provide optional `termux-services` (runit) integration script in M9 |
| **IPv4/IPv6 & `127.0.0.1` loopback quirks** | Dual-stack mismatches or Android private DNS | Bind explicitly to `127.0.0.1` by default; make bind host/port configurable; avoid hardcoding `localhost` in health checks |
| **`/proc` restrictions on newer Android** | Android 10+ restricts some `/proc` stats for non-root UIDs | `system_service` gracefully handles `PermissionError` / missing metrics, reporting `null` + unavailable indicator rather than crashing |
| **Windows dev vs. Termux prod parity** | Development runs on Windows while target is Android/Linux | Use `pathlib`, NDJSON stdin/stdout IPC (not `AF_UNIX`), explicit UTF-8 encoding, and OS-aware signal handling (`SIGTERM` on POSIX, `terminate()` on Windows) |

---

## 9. Architectural Assumptions & Risks

### Assumptions
1. **Single-owner / small-team local control plane:** Termux AI OS primarily serves one device owner (with RBAC roles `admin`, `operator`, `viewer` ready for multi-user or read-only monitoring access).
2. **External APIs first:** M1–M9 target cloud LLM providers (`openai`, `gemini`, `openrouter`, `deepseek`); local `llama.cpp` inference arrives in M10.
3. **One process per active agent:** Gives strong crash isolation and independent restart/log/lifecycle tracking at the cost of a small Python interpreter overhead (~25–45 MB RSS per worker; mitigated by configurable concurrency cap).
4. **Python 3.11+ & Node 20+ (dev/build only):** Termux hosts the Python backend + prebuilt `frontend/dist/`. Node.js is **not** required on Android at runtime.
5. **Single-node SQLite:** Concurrent writes stay moderate; WAL mode + short transactions + single-writer serialization prevent `database is locked` errors.

### Key Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Android kills control plane or workers under memory pressure | High | Medium | Wake-lock docs, low memory footprint, `desired_state` reconciliation, bounded concurrency |
| Malicious or buggy Python plugin/MCP server escapes sandbox | Medium | High | Plugins disabled by default, SHA-256 integrity hash, explicit admin approval, restricted MCP env/cwd, no shell tool; documented trust warning for in-process Python plugins |
| API key leakage via logs, exceptions, or agent context | Medium | Critical | Separate `provider_secrets` table, workers never receive keys, centralized redaction filter, structured safe errors |
| SQLite lock contention under high log volume | Medium | Medium | WAL mode, busy timeout, batched/async log writes, dedicated repository layer |
| LAN exposure without TLS | Medium | High | Default bind `127.0.0.1`; explicit opt-in flag + startup warning for non-loopback bind; recommend Tailscale/WireGuard or reverse proxy for remote access |
| Provider API schema drift | Medium | Low | Isolated adapter classes with mock-based contract tests |
| Oversized frontend bundle slowing mobile WebView | Low | Low | Route-level lazy loading (`React.lazy`), minimal dependencies, lightweight CSS |
