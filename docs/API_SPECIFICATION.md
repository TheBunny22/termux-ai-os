# Termux AI OS — API Specification

> **Status:** Phase 6 Implemented (REST Auth + `ws-ticket`, **Authenticated WebSocket `/api/v1/ws`**, **JSON-RPC 2.0 `/api/v1/rpc`**, **Runs & Streaming `/agents/{id}/runs` + `/messages`**, Providers + Encrypted Vault + Live `ProviderAdapter` Gateway, Agent CRUD/Permissions/Supervisor `start`/`stop`/`restart`/`processes`, Plugin & MCP Registry, Tools, Logs, Audit, System Info/Metrics/Overview, Settings & Backups).  
> **Deferred:** Built-in sandboxed tool execution loop & live MCP transport (`M7`), local `llama.cpp` adapter (`M10`), and Termux packaging (`M9`).  
> **CSRF Note:** `POST /auth/login` sets both `tao_session` (`HttpOnly; SameSite=Strict`) and `tao_csrf` (`SameSite=Strict`) double-submit cookie so SPA page reloads retain CSRF headers safely without storing tokens in `localStorage`.  
> **Single Source of Truth:** REST (`/api/v1/*`), JSON-RPC 2.0 (`/api/v1/rpc`), and WebSocket (`/api/v1/ws`) **must** delegate to the exact same internal service layer (`backend/app/services/`).

---

## 1. Conventions & Cross-Cutting Rules

- **Base URL (REST):** `/api/v1`
- **JSON-RPC 2.0 endpoint:** `POST /api/v1/rpc`
- **WebSocket endpoint:** `GET /api/v1/ws`
- **Content-Type:** `application/json; charset=utf-8`
- **Request Correlation:** Every response includes `X-Request-Id` header (echoes validated client value or generates UUID v4).
- **Pagination:** List endpoints accept `?limit=50&offset=0` (max `limit=200`) or cursor `?before_id=<id>&limit=50` for append-only logs/audit.
- **Authentication:**
  - Browser clients: `HttpOnly; SameSite=Strict` session cookie (`tao_session`) + `X-CSRF-Token` header on all state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`).
  - Programmatic clients: `Authorization: Bearer <api_token>` header (scoped; CSRF not required when authenticating solely via Bearer token).
  - WebSocket: `tao_session` cookie (with strict `Origin` header check) **or** single-use ticket obtained from `POST /api/v1/auth/ws-ticket` (never send long-lived tokens in URL query strings).
- **Authorization (RBAC):**
  - `viewer`: Read-only access to status, agents, runs, messages, logs, system metrics, non-secret provider/plugin/MCP listings.
  - `operator`: Everything in `viewer` + create/start/stop/restart agents, create/cancel runs, test providers, sync MCP tools.
  - `admin`: Everything in `operator` + manage provider secrets, create/delete/enable plugins & MCP servers, edit permissions, manage users/tokens/settings, read audit logs, trigger backups.

---

## 2. Standard Error Envelope

### REST Error Response
```json
{
  "error": {
    "code": "AGENT_NOT_FOUND",
    "message": "The requested agent does not exist.",
    "details": {},
    "request_id": "d2f6a2e0-6c2b-4d4a-8c34-61f1085c4f9a"
  }
}
```
Stack traces, SQL queries, filesystem absolute paths, provider API keys, and raw upstream secrets are **never** returned.

### Error Code Mapping

| Domain Code | HTTP | JSON-RPC Code | Description |
|-------------|------|---------------|-------------|
| `PARSE_ERROR` | 400 | `-32700` | Invalid JSON payload |
| `INVALID_REQUEST` | 400 | `-32600` | Malformed request / RPC envelope |
| `METHOD_NOT_FOUND` | 404 | `-32601` | Unknown JSON-RPC method |
| `VALIDATION_ERROR` | 422 | `-32602` | Pydantic input validation failed |
| `INTERNAL_ERROR` | 500 | `-32603` | Unexpected sanitized server error |
| `UNAUTHENTICATED` | 401 | `-32001` | Missing, expired, or revoked credentials |
| `FORBIDDEN` | 403 | `-32002` | Insufficient role, scope, or CSRF check failed |
| `NOT_FOUND` | 404 | `-32003` | Resource not found |
| `CONFLICT` | 409 | `-32004` | Duplicate slug/name or invalid state transition |
| `RATE_LIMITED` | 429 | `-32005` | Rate limit exceeded |
| `POLICY_DENIED` | 403 | `-32006` | Permission/SSRF/workspace/allowlist violation |
| `PROVIDER_ERROR` | 502 | `-32007` | Upstream model provider call failed |
| `RUNTIME_ERROR` | 500 | `-32008` | Agent subprocess/IPC error |
| `CAPACITY_EXCEEDED` | 429 | `-32009` | Max running agents or concurrency cap reached |
| `NOT_IMPLEMENTED` | 501 | `-32010` | Adapter or feature reserved for a later milestone |
| `PROVIDER_AUTH_ERROR` | 502 | `-32011` | Upstream provider rejected credentials |
| `PROVIDER_RATE_LIMITED` | 429 | `-32012` | Upstream provider rate-limited request |
| `PROVIDER_SECRET_MISSING` | 400 | `-32013` | Provider requires a configured API key |
| `PROVIDER_DISABLED` | 400 | `-32014` | Referenced provider is disabled |
| `MCP_ERROR` | 502 | `-32015` | MCP transport or JSON-RPC error |
| `MCP_TIMEOUT` | 504 | `-32016` | MCP server request timed out |
| `PLUGIN_INVALID` | 400 | `-32017` | Plugin directory missing/invalid manifest |
| `PLUGIN_LOAD_ERROR` | 500 | `-32018` | Plugin module or tool handler failed to load |

*(Run-record `error_code` values persisted on `agent_runs` also include `AGENT_NOT_FOUND`, `INVALID_PARAMETERS`, and `PROVIDER_NOT_ASSIGNED`.)*

---

## 3. REST API Endpoints (`/api/v1`)

### 3.1 Health
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/health` | Public (minimal) | Returns `{"status": "ok", "service": "termux-ai-os", "environment", "timestamp"}` (no secrets/paths) |
| `GET` | `/health/live` | Public (minimal) | Returns `{"status": "ok"}` only (no versions/paths/secrets) |
| `GET` | `/health/ready` | `viewer+` | Returns DB, supervisor, and EventBus readiness *(planned: M1)* |

### 3.2 Authentication & Tokens
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/auth/setup-status` | Public (minimal) | Returns `{"needs_setup": true/false}` only |
| `POST` | `/auth/setup` | Bootstrap token | Creates initial `admin` user (only allowed when 0 users exist) |
| `POST` | `/auth/login` | Public (rate-limited) | Authenticates user, sets `tao_session` cookie, returns user + CSRF token |
| `POST` | `/auth/logout` | Session | Revokes current session & clears cookie |
| `GET` | `/auth/me` | Authenticated | Current user profile, role, active CSRF token |
| `POST` | `/auth/change-password` | Authenticated | Rotates password, revokes other active sessions |
| `POST` | `/auth/ws-ticket` | Authenticated | Issues short-lived (30 s) single-use ticket for WebSocket auth |
| `GET` | `/auth/sessions` | Authenticated | Lists active sessions (masked metadata, never token hashes) |
| `DELETE` | `/auth/sessions/{session_id}` | Authenticated | Revokes own session (or any session for `admin`) |
| `GET` | `/auth/tokens` | `admin` | Lists API tokens (`id`, `name`, `token_prefix`, `scopes`, `expires_at`) |
| `POST` | `/auth/tokens` | `admin` | Creates scoped Bearer token (raw secret returned **once**) |
| `DELETE` | `/auth/tokens/{token_id}` | `admin` | Revokes API token |

### 3.3 Agents & Lifecycle
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/agents` | `viewer+` | List agents (filter by `state`, `provider_id`, `q`) |
| `POST` | `/agents` | `operator+` | Create agent definition & isolated workspace dir |
| `GET` | `/agents/{agent_id}` | `viewer+` | Full agent details + current process summary |
| `PATCH` | `/agents/{agent_id}` | `operator+` | Update non-destructive config (validated) |
| `DELETE` | `/agents/{agent_id}` | `admin` | Delete stopped/disabled agent (rejects if running unless stopped first) |
| `POST` | `/agents/{agent_id}/start` | `operator+` | Sets `desired_state=running`, triggers supervisor spawn |
| `POST` | `/agents/{agent_id}/stop` | `operator+` | Sets `desired_state=stopped`, initiates graceful stop |
| `POST` | `/agents/{agent_id}/restart` | `operator+` | Graceful stop + fresh spawn |
| `POST` | `/agents/{agent_id}/disable` | `admin` | Stops (if running) and prevents automatic start |
| `POST` | `/agents/{agent_id}/enable` | `admin` | Re-enables disabled agent to `stopped` state |
| `GET` | `/agents/{agent_id}/permissions` | `viewer+` | List agent permission grants |
| `PUT` | `/agents/{agent_id}/permissions` | `admin` | Replace/update agent permission grants |
| `GET` | `/agents/{agent_id}/processes` | `viewer+` | Process history (PID, exit codes, heartbeats, RSS/CPU) |
| `GET` | `/agents/{agent_id}/logs` | `viewer+` | Agent-scoped structured logs (optional `run_id`, `category`, `limit`) |

### 3.3.1 Templates, Import, Files, Schedules & Approvals
| Method | Path | Auth | Token scope | Purpose |
|--------|------|------|-------------|---------|
| `GET` | `/agent-templates` | `viewer+` | `agents:read` | Built-in and own templates |
| `POST` | `/agent-templates` | `operator+` | `agents:control` | Save an own template (`201`) |
| `DELETE` | `/agent-templates/{template_id}` | `operator+` | `agents:control` | Delete an own template |
| `GET` | `/agents/{agent_id}/export` | `viewer+` | `agents:read` | The agent's setup as JSON, without secrets |
| `POST` | `/agents/import` | `operator+`; `admin` if it grants tools or skills | `agents:control` | Create an agent from a setup (`201`, with `warnings`) |
| `GET` | `/agents/{agent_id}/files` | `viewer+` | `agents:read` | Files in the agent's folder |
| `GET` / `PUT` / `DELETE` | `/agents/{agent_id}/files/content?path=` | `viewer+` / `operator+` | `agents:read` / `agents:control` | Download, upload (raw body, max 1 MB), delete |
| `GET` / `POST` | `/agents/{agent_id}/schedules` | `viewer+` / `operator+` | `agents:read` / `runs:execute` | List, add (`every_minutes` 5–10080 or `daily_at` `HH:MM`; max 20) |
| `PUT` / `DELETE` | `/agents/{agent_id}/schedules/{schedule_id}` | `operator+` | `runs:execute` | Change, delete |
| `GET` | `/approvals` | `viewer+` | `agents:read` | Tool calls waiting for an answer |
| `POST` | `/approvals/{approval_id}` | `operator+` | `approvals:decide` | Answer with `{ "approve": true }` or `false` |

Templates, files, and schedules are REST only.

### 3.4 Runs & Interactive Console
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/agents/{agent_id}/conversations` | `viewer+` | List the agent's chats, most recent first |
| `POST` | `/agents/{agent_id}/conversations` | `operator+` | Start a new chat (`201`); returns the latest chat if it is still empty |
| `PATCH` | `/agents/{agent_id}/conversations/{conversation_id}` | `operator+` | Rename a chat (`title`, 1 to 80 characters) |
| `DELETE` | `/agents/{agent_id}/conversations/{conversation_id}` | `operator+` | Permanently delete a chat with its messages and runs (`204`); `409` while a run is active in it. Saved memories stay |
| `POST` | `/agents/{agent_id}/runs` | `operator+` | Submit prompt/task; optional `conversation_id`, else the most recent chat continues (`202 Accepted`). `409` unless the agent is started; `429` or a failed run with `TOKEN_LIMIT` when a token limit is used up |
| `GET` | `/agents/{agent_id}/runs` | `viewer+` | List runs for agent (optional `conversation_id`) |
| `GET` | `/agents/{agent_id}/runs/{run_id}` | `viewer+` | Run details, usage, status, error |
| `POST` | `/agents/{agent_id}/runs/{run_id}/cancel` | `operator+` | Request cooperative cancellation |
| `POST` | `/agents/{agent_id}/runs/{run_id}/retry` | `operator+` | Retry a terminal run (`202 Accepted`, creates a fresh run with same prompt) |
| `GET` | `/agents/{agent_id}/messages` | `viewer+` | Newest 100 messages in order (optional `conversation_id`) |

### 3.5 Providers (Credentials Stay Backend-Side)
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/providers` | `viewer+` | List providers (`has_secret`, `masked_hint` only — never keys) |
| `POST` | `/providers` | `admin` | Register provider configuration (SSRF-validated URL) |
| `GET` | `/providers/{provider_id}` | `viewer+` | Provider metadata + test status |
| `PATCH` | `/providers/{provider_id}` | `admin` | Update non-secret config |
| `DELETE` | `/providers/{provider_id}` | `admin` | Remove provider & cascade secret deletion |
| `PUT` | `/providers/{provider_id}/secret` | `admin` | Encrypt & store/rotate API key (`204` or masked summary) |
| `DELETE` | `/providers/{provider_id}/secret` | `admin` | Delete stored secret |
| `POST` | `/providers/{provider_id}/test` | `operator+` | Probe upstream provider connectivity & latency |
| `GET` | `/providers/{provider_id}/models` | `viewer+` | Fetch normalized available model list |

### 3.6 Plugins
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/plugins` | `viewer+` | List discovered/installed plugins |
| `POST` | `/plugins/discover` | `admin` | Rescan `$DATA_DIR/plugins/` for valid manifests |
| `GET` | `/plugins/{plugin_id}` | `viewer+` | Plugin details, hash, requested permissions |
| `POST` | `/plugins/{plugin_id}/enable` | `admin` | Approve integrity hash & enable plugin |
| `POST` | `/plugins/{plugin_id}/disable` | `admin` | Disable plugin & unregister its tools |
| `POST` | `/plugins/{plugin_id}/reload` | `admin` | Reload enabled plugin safely |
| `DELETE` | `/plugins/{plugin_id}` | `admin` | Unregister plugin metadata |

### 3.6.1 Agent Skills
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/skills` | `viewer+` | List known skills with approval state |
| `POST` | `/skills/discover` | `admin` | Rescan bundled skills and `$DATA_DIR/skills/` |
| `GET` | `/skills/{skill_id}` | `viewer+` | Current instructions, file list, and `content_hash` for review |
| `POST` | `/skills/{skill_id}/enable` | `admin` | Approve the reviewed `{ "content_hash" }`; `409` if files changed |
| `POST` | `/skills/{skill_id}/disable` | `admin` | Disable for all agents |
| `GET` | `/agents/{agent_id}/skills` | `viewer+` | Skills assigned to an agent |
| `PUT` | `/agents/{agent_id}/skills` | `admin` | Replace assignments with `{ "skill_ids": [...] }` (max 20); also sets the agent's `skill_load` grant |

API tokens need `tools:read` / `tools:control` for `/skills`, and `agents:read` / `agents:control` for agent assignments.

### 3.7 MCP Servers & Unified Tools
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/mcp/servers` | `viewer+` | List configured MCP servers |
| `POST` | `/mcp/servers` | `admin` | Add MCP server (allowlist/SSRF checked) |
| `GET` | `/mcp/servers/{server_id}` | `viewer+` | MCP server details & connection status |
| `PATCH` | `/mcp/servers/{server_id}` | `admin` | Update MCP config |
| `DELETE` | `/mcp/servers/{server_id}` | `admin` | Remove MCP server & its registered tools |
| `POST` | `/mcp/servers/{server_id}/connect` | `admin` | Connect MCP server |
| `POST` | `/mcp/servers/{server_id}/disconnect` | `admin` | Disconnect MCP server |
| `POST` | `/mcp/servers/{server_id}/sync-tools` | `operator+` | Refresh tool definitions from MCP server |
| `GET` | `/mcp/servers/{server_id}/tools` | `viewer+` | Tools exposed by this server |
| `GET` | `/tools` | `viewer+` | Unified tool catalog (`builtin`, `plugin`, `mcp`) |
| `PATCH` | `/tools/{tool_id}` | `admin` | Update global `enabled`, `timeout_sec`, `max_output_bytes` |

### 3.8 Logs, Audit, System Monitoring & Settings
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/logs` | `viewer+` | Query `event_logs` (`level`, `category`, `agent_id`, `q`, cursor) |
| `GET` | `/audit` | `admin` | Query immutable `audit_logs` |
| `GET` | `/system/overview` | `viewer+` | Counts for agents, runs, providers, plugins, MCP, health |
| `GET` | `/system/metrics` | `viewer+` | Latest metrics + recent rolling `metrics_snapshots` |
| `GET` | `/system/info` | `viewer+` | Safe non-secret runtime metadata (OS arch, uptime, Termux flag) |
| `GET` | `/settings` | `viewer+` | Read typed operational settings |
| `PATCH` | `/settings` | `admin` | Update validated operational settings |
| `GET` | `/settings/secrets` | `viewer+` | Which search keys are saved (`tavily`, `brave`, `github`; masked hint only) |
| `PUT` / `DELETE` | `/settings/secrets/{name}` | `admin` | Save (write-only) or delete a search key |
| `POST` | `/system/backups` | `admin` | Trigger verified online SQLite backup |

### 3.8.1 Control Center
| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/control` | `admin`, signed in | State, model, and system agent (`agent` is `null` until set up), and whether its skill is approved |
| `PUT` | `/control` | `admin`, signed in | `{provider_id, model, enabled}`. Creates the system agent the first time; `enabled: false` stops it and its runs |
| `GET` | `/control/actions` | `admin`, signed in | The newest 30 proposed changes, waiting ones first: `title`, `notes`, `changes` (`field`, `before`, `after`), `status`, `undoable`, `error`, `expires_at` |
| `POST` | `/control/actions/{id}` | `admin`, signed in | `{approve: true\|false}`. Applies the stored values or refuses them. `409` when it was already answered, replaced, or expired |
| `POST` | `/control/actions/{id}/undo` | `admin`, signed in | Puts the old values back. `409` when it cannot be undone |

`200` means that the answer was accepted. Read `status` to see whether the change was made: `applied`, `failed` (nothing changed, see `error`), or `unknown` (interrupted; check the target). The other values are `pending`, `applying`, `refused`, `expired`, `undoing`, and `undone`. An undo that was not possible stays `applied` with an `error`. The event `control.actions_changed` on `agent:{system agent ID}` says that the list should be read again; it carries no details.

API tokens get `403`, whatever their role. Chats use the ordinary run and conversation endpoints with the system agent's ID. For everyone else that ID answers `404`, and the agent is never in lists, counts, logs, or live events. Editing, deleting, exporting, scheduling, and changing its tools or skills answer `409`, also for administrators.

### 3.9 Sample Request / Response (`POST /api/v1/agents`)

**Request:**
```json
{
  "slug": "research-bot",
  "name": "Research Assistant",
  "description": "Summarizes notes inside its workspace.",
  "provider_id": "2c9f2a3e-9d6a-4f3f-9d1a-f77e1b189a10",
  "model": "gpt-4o-mini",
  "system_prompt": "You are a concise research assistant.",
  "restart_policy": "on_failure",
  "max_restarts": 5,
  "heartbeat_interval_sec": 10,
  "max_concurrent_runs": 1,
  "parameters": {
    "temperature": 0.2,
    "max_tokens": 1024
  }
}
```

**Response (`201 Created`):**
```json
{
  "id": "b14a7f24-0f45-4c3f-a8fd-94a3ad39f209",
  "slug": "research-bot",
  "name": "Research Assistant",
  "description": "Summarizes notes inside its workspace.",
  "provider_id": "2c9f2a3e-9d6a-4f3f-9d1a-f77e1b189a10",
  "model": "gpt-4o-mini",
  "lifecycle_state": "created",
  "desired_state": "stopped",
  "restart_policy": "on_failure",
  "max_restarts": 5,
  "heartbeat_interval_sec": 10,
  "max_concurrent_runs": 1,
  "workspace_dir": "workspaces/agents/b14a7f24-0f45-4c3f-a8fd-94a3ad39f209",
  "parameters": {
    "temperature": 0.2,
    "max_tokens": 1024
  },
  "last_error": null,
  "active_process": null,
  "created_at": "2026-12-21T00:00:00.000Z",
  "updated_at": "2026-12-21T00:00:00.000Z"
}
```

---

## 4. JSON-RPC 2.0 Specification (`POST /api/v1/rpc`)

- Strictly conforms to **JSON-RPC 2.0** (`"jsonrpc": "2.0"`).
- Batch requests allowed with a hard cap of **20 calls per HTTP request**.
- Every method enforces the **same auth, CSRF, RBAC, and Pydantic validation** as REST and invokes the **exact same service method**.
- Secrets **cannot** be read through JSON-RPC.

### Request / Response Example
```json
{
  "jsonrpc": "2.0",
  "id": "req-1",
  "method": "agent.start",
  "params": {
    "agent_id": "b14a7f24-0f45-4c3f-a8fd-94a3ad39f209"
  }
}
```
```json
{
  "jsonrpc": "2.0",
  "id": "req-1",
  "result": {
    "id": "b14a7f24-0f45-4c3f-a8fd-94a3ad39f209",
    "lifecycle_state": "starting",
    "desired_state": "running"
  }
}
```

### Canonical Method Registry

| Namespace | Method | Min Role | Backing Service |
|-----------|--------|----------|-----------------|
| `system` | `system.overview`, `system.metrics`, `system.info` | `viewer` | `SystemService` |
| `agent` | `agent.list`, `agent.get`, `agent.processes.list`, `agent.messages.list` | `viewer` | `AgentService` / `RunService` |
| `agent` | `agent.create`, `agent.update`, `agent.start`, `agent.stop`, `agent.restart` | `operator` | `AgentService` |
| `agent` | `agent.delete`, `agent.disable`, `agent.enable`, `agent.permissions.update` | `admin` | `AgentService` |
| `approval` | `approval.list` | `viewer` | `ApprovalService` |
| `approval` | `approval.decide` | `operator` | `ApprovalService` |
| `agent.conversation` | `agent.conversation.list` | `viewer` | `ConversationService` |
| `agent.conversation` | `agent.conversation.create`, `agent.conversation.rename`, `agent.conversation.delete` | `operator` | `ConversationService` |
| `agent.run` | `agent.run.list`, `agent.run.get` | `viewer` | `RunService` |
| `agent.run` | `agent.run.create`, `agent.run.cancel` | `operator` | `RunService` |
| `provider` | `provider.list`, `provider.models.list` | `viewer` | `ProviderService` |
| `provider` | `provider.test` | `operator` | `ProviderService` |
| `plugin` | `plugin.list` | `viewer` | `ExtensionService` |
| `plugin` | `plugin.enable`, `plugin.disable`, `plugin.reload` | `admin` | `ExtensionService` |
| `skill` | `skill.list`, `skill.get` | `viewer` | `SkillService` |
| `skill` | `skill.discover`, `skill.enable`, `skill.disable` | `admin` | `SkillService` |
| `agent.skills` | `agent.skills.list` | `viewer` | `SkillService` |
| `agent.skills` | `agent.skills.set` | `admin` | `SkillService` |
| `mcp` | `mcp.list` | `viewer` | `ExtensionService` |
| `mcp` | `mcp.syncTools` | `admin` | `ExtensionService` |
| `tool` | `tool.list`, `tool.history` | `viewer` | `ExtensionService` |
| `tool` | `tool.invoke` | `operator` | `ExtensionService` (`ToolExecutor`) |
| `logs` | `logs.query` | `viewer` | `LogService` |
| `audit` | `audit.query` | `admin` | `AuditService` |
| `settings` | `settings.get` | `viewer` | `SettingsService` |
| `settings` | `settings.update` | `admin` | `SettingsService` |
| `control` | `control.get`, `control.configure`, `control.action.list`, `control.action.decide` (`action_id`, `approve`), `control.action.undo` (`action_id`) | `admin`, signed in | `SystemAgentService`, `SystemActionService` |

*(No `terminal.exec` or shell method exists anywhere in REST, JSON-RPC, or WebSocket.)*

### Phase 7 Extension & Tool REST Endpoints (Live)

| Method & Path | Min Role | Description |
|---------------|----------|-------------|
| `POST /api/v1/plugins/register` | `admin` | Register a single plugin directory under `plugins_dir` (starts `disabled`/`discovered`, computes SHA-256 over `manifest.json` + entrypoint). |
| `POST /api/v1/plugins/{id}/reload` | `admin` | Verify SHA-256 integrity hash and reload plugin tool handlers (fails closed on mismatch). |
| `POST /api/v1/mcp/servers/{id}/connect` | `admin` | Connect to an allowlisted stdio or SSRF-guarded HTTPS MCP server and sync tools. |
| `POST /api/v1/mcp/servers/{id}/disconnect` | `admin` | Disable server and unregister its in-memory tool handlers. |
| `POST /api/v1/mcp/servers/{id}/sync-tools` | `admin` | Re-sync MCP tool definitions into `registered_tools`. |
| `PUT /api/v1/mcp/servers/{id}/secret` | `admin` | Store a write-only, AES-256-GCM-encrypted Bearer token (HTTP), or the value of one variable named in `env_key` (stdio). |
| `DELETE /api/v1/mcp/servers/{id}/secret` | `admin` | Clear stored MCP Bearer token. |
| `GET /api/v1/tools/history` | `viewer` | Query persisted `event_logs` tool execution history (`category="tool"`, optional `agent_id`, `limit`). |
| `POST /api/v1/agents/{agent_id}/tools/invoke` | `operator` | Execute an approved builtin/plugin/MCP tool through `ToolExecutor` (default-deny tool + plugin/MCP assignment, timeout, output cap, redaction, WS events). |

### Phase 8 System Monitoring & Backup/Restore Endpoints (Live)

| Method & Path | Min Role / Scope | Description |
|---------------|------------------|-------------|
| `GET /api/v1/system/metrics` | `viewer` / `settings:read` | Returns SQLite size, agent/run counts, disk usage, Linux/Termux `/proc/meminfo` memory, control-plane RSS, and 1-minute load average. |
| `GET /api/v1/system/backups` | `viewer` / `settings:read` | Lists `.db` backups inside `backups_dir` with `PRAGMA integrity_check` status. |
| `POST /api/v1/system/backups` | `admin` / `settings:control` | Creates a verified online SQLite backup (`0600`). |
| `POST /api/v1/system/backups/{filename}/restore` | `admin` / `settings:control` | Verifies backup integrity, takes an automatic `pre-restore-*.db` safety backup, and restores via SQLite online backup API. |

---

## 5. WebSocket Protocol (`/api/v1/ws`)

### Connection & Auth Handshake
1. Client connects to `ws(s)://<host>/api/v1/ws` (with session cookie) **or** `ws(s)://<host>/api/v1/ws?ticket=<single-use-ticket>` (where `<single-use-ticket>` expires in 30 s and is consumed immediately).
2. Server validates `Origin` header (for cookie auth) against allowed origin list.
3. Server validates auth **before** accepting subscriptions; unauthorized connections are closed immediately with code `4401` (`UNAUTHENTICATED`).
4. Server sends `connection.ready` envelope with connection ID and allowed channels (e.g., `audit` restricted to `admin`).

### Client -> Server Frames
```json
{ "type": "subscribe", "channels": ["overview", "agent:b14a7f24-...", "system.metrics"] }
{ "type": "unsubscribe", "channels": ["system.metrics"] }
{ "type": "ping", "ts": "2026-12-21T00:00:10.000Z" }
```

### Server -> Client Event Envelope
```json
{
  "id": "evt-9b81e2c4-...",
  "type": "run.token",
  "channel": "run:f2a1c903-...",
  "timestamp": "2026-12-21T00:00:11.240Z",
  "payload": {
    "run_id": "f2a1c903-...",
    "agent_id": "b14a7f24-...",
    "delta": "Hello"
  }
}
```

### Canonical Channels & Event Types

| Channel | Min Role | Event Types |
|---------|----------|-------------|
| `overview` | `viewer` | `overview.updated` |
| `system.metrics` | `viewer` | `system.metrics` |
| `agents` | `viewer` | `agent.created`, `agent.updated`, `agent.deleted`, `agent.state_changed` |
| `agent:<agent_id>` | `viewer` | `agent.state_changed`, `agent.heartbeat`, `agent.process_exited`, `agent.log`, `run.started`, `run.completed`, `run.failed`, `run.cancelled` |
| `run:<run_id>` | `viewer` | `run.started`, `run.token`, `run.tool_call`, `run.tool_result`, `run.usage`, `run.completed`, `run.failed`, `run.cancelled` |
| `logs` | `viewer` | `log.entry` |
| `audit` | `admin` | `audit.entry` |

### Limits & Backpressure
- Max concurrent WS connections per user: 10 (global cap 30).
- Max subscriptions per connection: 50.
- Max inbound frame size: 16 KB.
- Bounded outbound queue per client (e.g., 256 messages); slow consumers are closed with code `1008`/`4408` to protect Termux RAM.
- Session revocation immediately closes associated active WebSocket connections.

---

## 6. Inbound Streamable HTTP MCP Server (`POST /mcp`) *(Opt-In, Tier 1 Read-Only)*

- **Disabled by default.** Enable via `TERMUX_AI_OS_MCP_SERVER_ENABLED=true`.
- **Transport:** Stateless HTTP `POST /mcp` (`application/json`). `GET`/`DELETE /mcp` return `405 Method Not Allowed` (`Allow: POST`), and non-enabled SPA fallback never serves `index.html` for `/mcp`.
- **Protocol versions:** Advertises `2026-07-28` (`server/discover` with `cacheScope: "private"`) and `2025-11-25` (`initialize`, `notifications/initialized`). Unsupported versions return JSON-RPC error `-32022`. JSON-RPC batching is rejected.
- **Auth & protection:**
  - Reuses `require_principal` (scoped Bearer `tao_*` token recommended; returns `401` + `WWW-Authenticate: Bearer realm="termux-ai-os-mcp"` when missing/invalid).
  - Strict `Origin` validation (returns `403` on untrusted browser origins; CLI clients omitting `Origin` are permitted).
  - Sliding-window per-token/user rate limit (`TERMUX_AI_OS_MCP_RATE_LIMIT_PER_MIN`, default `60/min`, HTTP `429`).
  - Strict JSON Schema validation (`additionalProperties: false`, type/bounds/enum checks), timeout (`TERMUX_AI_OS_MCP_TOOL_TIMEOUT_SEC`, default `15s`), `64 KiB` output cap, centralized secret redaction, and `audit_logs` recording (`mcp.tool_called`, `mcp.tool_denied`, `mcp.tool_failed`, `mcp.rate_limited`) via `SystemService.record_audit`.
- **Exposed Tier 1 read-only tools (scope-filtered per caller; zero mutations, zero secrets, zero shell):**
  - `settings:read`: `system_overview`, `system_info`, `system_metrics`, `ponytail_status` (reports verified Ponytail preset metadata; `is_mcp_server: false`)
  - `agents:read`: `agents_list`, `agent_get`, `agent_processes`, `agent_runs_list`, `agent_run_get`, `agent_messages_list`
  - `providers:read`: `providers_list` (metadata & `masked_hint` only), `provider_models`
  - `tools:read`: `plugins_list`, `mcp_servers_list`, `tools_list`, `tool_history`
  - `logs:read`: `logs_query`

### Client Connection Examples (Loopback Only)

- **Claude Code:** `claude mcp add --transport http termux-ai-os http://127.0.0.1:8000/mcp --header "Authorization: Bearer <tao_token>"`
- **Google Antigravity (`~/.gemini/config/mcp_config.json`):** `{"mcpServers": {"termux-ai-os": {"url": "http://127.0.0.1:8000/mcp", "headers": {"Authorization": "Bearer <tao_token>"}}}}`
- **OpenCode (`opencode.jsonc`):** `{"mcp": {"termux-ai-os": {"type": "remote", "url": "http://127.0.0.1:8000/mcp", "oauth": false, "headers": {"Authorization": "Bearer {env:TERMUX_AI_OS_API_TOKEN}"}}}}`

*(Remote access must use HTTPS or a private mesh VPN such as Tailscale/WireGuard.)*

---

## Provider Extensions (`anthropic`, `opencode`, `custom`)

- `POST /api/v1/providers` and `PATCH /api/v1/providers/{provider_id}` accept `provider_type` values `openai | gemini | openrouter | deepseek | anthropic | nvidia | opencode | custom | llamacpp` and non-secret `options` (`protocol`, `auth_mode`, `username`, `allow_loopback_http`, `custom_headers`, `manual_models`). Forbidden headers and CRLF sequences are stripped server-side.
- `PUT /api/v1/providers/{provider_id}/secret` accepts `api_key` with `min_length = 4` to support short local OpenCode server passwords (stored encrypted, write-only).
- `POST /api/v1/providers/{provider_id}/test` accepts optional JSON body `{ "verify_inference": bool, "model": string | null }`. Returns `inference_verified: bool` alongside `status`, `latency_ms`, `message`, and `model_count`. For `nvidia`, whose model list is public, the test also sends a chat request without messages: 401 or 403 means the key is refused, and `message` says so when the key could not be checked.
- `GET /api/v1/providers/{provider_id}/models` merges `options.manual_models` (`source: "manual"`) with live adapter discovery (`source: "discovered"`), returning manual models as a fallback if upstream discovery fails. Includes optional `supports_streaming` and `supports_tools` flags.
- Calling `complete_with_provider()` or `stream_with_provider()` against a disabled provider fails with `PROVIDER_DISABLED` (HTTP 400).

---

## Agent Core Endpoints (`/api/v1`)

- `GET /execution-profiles` · `POST /execution-profiles` · `DELETE /execution-profiles/{profile_id}` (custom only).
- `GET /agents/{agent_id}/intelligence` · `PUT /agents/{agent_id}/intelligence`.
- `GET /agents/{agent_id}/memory` · `POST /agents/{agent_id}/memory` · `POST /agents/{agent_id}/memory/search` · `GET /agents/{agent_id}/memory/summary` · `PATCH /agents/{agent_id}/memory/{memory_id}` · `DELETE /agents/{agent_id}/memory/{memory_id}` · `DELETE /agents/{agent_id}/memory`.
- `GET /agents/{agent_id}/runs/{run_id}/state` · `POST /agents/{agent_id}/runs/{run_id}/recover`.
- `GET /system/workforce-stats` — real SQLite-aggregated workforce, run, token, tool, and memory statistics plus per-agent live snapshots.
