# Termux AI OS — Database Design

> **Status:** Milestone M0 (Design Baseline)  
> **Engine:** SQLite 3 (WAL mode, `PRAGMA foreign_keys = ON`)  
> **Data Access Strategy:** Pure-Python `sqlite3` behind isolated repository interfaces in `backend/app/db/repositories/` with versioned SQL migrations (`backend/app/db/migrations/`).

---

## 1. Design Principles & SQLite Pragmas

- **Isolation:** No raw SQL outside `backend/app/db/repositories/`. Repository interfaces live in `backend/app/domain/interfaces.py` so migrations to another database backend remain feasible.
- **Primary keys:** UUID v4 stored as `TEXT` (prevents predictable ID enumeration and supports clean export/backup).
- **Timestamps:** ISO-8601 UTC strings (`TEXT`, format `YYYY-MM-DDTHH:MM:SS.sssZ`).
- **Booleans:** `INTEGER` with `CHECK (col IN (0, 1))`.
- **JSON payloads:** Stored as `TEXT` with `CHECK (json_valid(col))` where supported, validated by Pydantic at the service boundary.
- **Secret isolation:** Provider API key ciphertexts live in a dedicated `provider_secrets` table—never in `provider_configs`—so configuration reads never touch encrypted secrets.
- **Connection PRAGMAs (applied on every connection):**
  ```sql
  PRAGMA journal_mode = WAL;
  PRAGMA synchronous = NORMAL;
  PRAGMA foreign_keys = ON;
  PRAGMA busy_timeout = 5000;
  PRAGMA temp_store = MEMORY;
  ```
- **Single-writer discipline:** Write operations are serialized through a lightweight async write lock inside `Database` to prevent `SQLITE_BUSY` errors on Termux flash storage.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ sessions : owns
    users ||--o{ api_tokens : owns
    users ||--o{ agent_runs : initiates
    users ||--o{ audit_logs : triggers

    provider_configs ||--o| provider_secrets : secures
    provider_configs ||--o{ agents : backs

    agents ||--o{ agent_permissions : grants
    agents ||--o{ agent_processes : spawns
    agents ||--o{ agent_runs : executes
    agents ||--o{ agent_messages : records
    agents ||--o{ event_logs : emits

    agent_processes ||--o{ agent_runs : hosts
    agent_runs ||--o{ agent_messages : produces
    agent_runs ||--o{ event_logs : logs

    plugins ||--o{ registered_tools : exposes
    mcp_servers ||--o{ registered_tools : exposes
```

---

## 3. Table Specifications

### 3.1 `schema_migrations`
Tracks applied SQL migrations in deterministic order.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `version` | `INTEGER` | `PRIMARY KEY` | Sequential migration number (e.g., `1`, `2`) |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Filename stem (e.g., `0001_initial`) |
| `checksum` | `TEXT` | `NOT NULL` | SHA-256 of migration file to detect tampering |
| `applied_at` | `TEXT` | `NOT NULL` | UTC timestamp applied |

---

### 3.2 `users`
Local dashboard accounts.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `username` | `TEXT` | `NOT NULL UNIQUE` | Normalized lowercase handle |
| `password_hash` | `TEXT` | `NOT NULL` | Salted `scrypt` (or `argon2id`) encoded hash |
| `role` | `TEXT` | `NOT NULL CHECK(role IN ('admin','operator','viewer'))` | RBAC role |
| `is_active` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))` | Account enabled flag |
| `failed_login_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Brute-force lockout counter |
| `locked_until` | `TEXT` | `NULL` | Temporary lockout expiry UTC |
| `last_login_at` | `TEXT` | `NULL` | Last successful login |
| `created_at` | `TEXT` | `NOT NULL` | Created timestamp |
| `updated_at` | `TEXT` | `NOT NULL` | Updated timestamp |

---

### 3.3 `sessions`
Opaque server-side browser sessions. Raw tokens are **never** stored.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `user_id` | `TEXT` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Owner |
| `token_hash` | `TEXT` | `NOT NULL UNIQUE` | SHA-256 hex digest of session cookie token |
| `csrf_token_hash` | `TEXT` | `NOT NULL` | SHA-256 digest of paired CSRF token |
| `user_agent` | `TEXT` | `NULL` | Truncated UA string for session display |
| `ip_address` | `TEXT` | `NULL` | Originating IP at creation |
| `expires_at` | `TEXT` | `NOT NULL` | Absolute expiry UTC |
| `last_seen_at` | `TEXT` | `NOT NULL` | Idle-timeout tracking UTC |
| `revoked_at` | `TEXT` | `NULL` | Set on logout or forced revocation |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |

**Indexes:** `idx_sessions_user_id`, `idx_sessions_expires_at`.

---

### 3.4 `api_tokens`
Scoped programmatic Bearer tokens (for CLI/JSON-RPC automation). Raw secret shown **once** on creation.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `user_id` | `TEXT` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Owner |
| `name` | `TEXT` | `NOT NULL` | User-chosen label |
| `token_prefix` | `TEXT` | `NOT NULL` | Non-secret prefix for display (e.g., `tao_k9x2`) |
| `token_hash` | `TEXT` | `NOT NULL UNIQUE` | SHA-256 digest of full token |
| `scopes_json` | `TEXT` | `NOT NULL` | JSON array of permitted scopes |
| `expires_at` | `TEXT` | `NULL` | Optional expiry UTC |
| `last_used_at` | `TEXT` | `NULL` | Last authenticated use |
| `revoked_at` | `TEXT` | `NULL` | Revocation timestamp |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |

**Indexes:** `idx_api_tokens_user_id`.

---

### 3.5 `provider_configs`
Non-secret configuration for model provider adapters.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Display name (e.g., `Primary OpenAI`) |
| `provider_type` | `TEXT` | `NOT NULL CHECK(provider_type IN ('openai','gemini','openrouter','deepseek','llamacpp'))` | Adapter key |
| `base_url` | `TEXT` | `NOT NULL` | Validated HTTPS endpoint (loopback HTTP allowed for future `llamacpp`) |
| `default_model` | `TEXT` | `NULL` | Default model identifier |
| `enabled` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))` | Active flag |
| `options_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Non-secret adapter options (timeout, org header name, etc.) |
| `last_test_status` | `TEXT` | `NOT NULL DEFAULT 'untested' CHECK(last_test_status IN ('untested','ok','error'))` | Latest probe result |
| `last_test_at` | `TEXT` | `NULL` | Last probe timestamp |
| `last_test_error` | `TEXT` | `NULL` | Sanitized error summary (no secrets) |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |
| `updated_at` | `TEXT` | `NOT NULL` | Update timestamp |

---

### 3.6 `provider_secrets`
Encrypted credentials strictly isolated from `provider_configs`.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `provider_id` | `TEXT` | `PRIMARY KEY REFERENCES provider_configs(id) ON DELETE CASCADE` | Owning provider |
| `ciphertext` | `BLOB` | `NOT NULL` | Authenticated ciphertext (AES-256-GCM / Fernet) |
| `nonce` | `BLOB` | `NOT NULL` | Unique encryption nonce/IV (if AES-GCM) |
| `key_version` | `INTEGER` | `NOT NULL DEFAULT 1` | Master key version for rotation |
| `masked_hint` | `TEXT` | `NOT NULL` | Safe UI hint (e.g., `••••abcd`) |
| `updated_at` | `TEXT` | `NOT NULL` | Last rotation timestamp |

> API responses may **only** expose `has_secret: boolean`, `masked_hint`, and `updated_at`—never `ciphertext` or decrypted values.

---

### 3.7 `agents`
Agent definitions and desired lifecycle configuration.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `slug` | `TEXT` | `NOT NULL UNIQUE` | URL-safe identifier (`[a-z0-9-]+`) |
| `name` | `TEXT` | `NOT NULL` | Human-readable display name |
| `description` | `TEXT` | `NOT NULL DEFAULT ''` | Purpose summary |
| `provider_id` | `TEXT` | `NULL REFERENCES provider_configs(id) ON DELETE SET NULL` | Bound provider adapter |
| `model` | `TEXT` | `NOT NULL` | Model ID passed to provider gateway |
| `system_prompt` | `TEXT` | `NOT NULL DEFAULT ''` | Agent instructions |
| `lifecycle_state` | `TEXT` | `NOT NULL DEFAULT 'created' CHECK(lifecycle_state IN ('created','starting','running','stopping','stopped','restarting','crashed','error','disabled'))` | Current observed state |
| `desired_state` | `TEXT` | `NOT NULL DEFAULT 'stopped' CHECK(desired_state IN ('running','stopped','disabled'))` | Target state for supervisor reconciliation |
| `restart_policy` | `TEXT` | `NOT NULL DEFAULT 'on_failure' CHECK(restart_policy IN ('never','on_failure','always'))` | Restart rule |
| `max_restarts` | `INTEGER` | `NOT NULL DEFAULT 5 CHECK(max_restarts >= 0 AND max_restarts <= 50)` | Max consecutive crash restarts |
| `heartbeat_interval_sec` | `INTEGER` | `NOT NULL DEFAULT 10 CHECK(heartbeat_interval_sec >= 2 AND heartbeat_interval_sec <= 120)` | Expected worker heartbeat interval |
| `max_concurrent_runs` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK(max_concurrent_runs >= 1 AND max_concurrent_runs <= 10)` | Concurrency limit per agent |
| `workspace_dir` | `TEXT` | `NOT NULL` | Relative/canonicalized directory under `workspaces/agents/<id>/` |
| `parameters_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Temperature, max_tokens, tool loop limit, etc. |
| `last_error` | `TEXT` | `NULL` | Sanitized last lifecycle error |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |
| `updated_at` | `TEXT` | `NOT NULL` | Update timestamp |

**Indexes:** `idx_agents_lifecycle_state`, `idx_agents_provider_id`.

---

### 3.8 `agent_permissions`
Explicit allow/deny grants scoped per agent (default-deny).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `agent_id` | `TEXT` | `NOT NULL REFERENCES agents(id) ON DELETE CASCADE` | Target agent |
| `scope_type` | `TEXT` | `NOT NULL CHECK(scope_type IN ('tool','plugin','mcp_server','workspace_path'))` | Resource category |
| `resource_id` | `TEXT` | `NOT NULL` | Tool ID/name, plugin ID, MCP server ID, or relative subpath |
| `action` | `TEXT` | `NOT NULL CHECK(action IN ('invoke','read','write'))` | Permitted action |
| `allowed` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK(allowed IN (0,1))` | Explicit grant flag |
| `constraints_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Optional caps (rate limit, max bytes, timeout override) |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |

**Unique constraint:** `UNIQUE(agent_id, scope_type, resource_id, action)`.

---

### 3.9 `agent_processes`
Historical and active OS subprocess records managed by the supervisor.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 (process generation ID) |
| `agent_id` | `TEXT` | `NOT NULL REFERENCES agents(id) ON DELETE CASCADE` | Owning agent |
| `pid` | `INTEGER` | `NULL` | OS PID once spawned |
| `status` | `TEXT` | `NOT NULL CHECK(status IN ('starting','running','stopping','exited','crashed','killed'))` | Process status |
| `started_at` | `TEXT` | `NOT NULL` | Spawn time UTC |
| `ready_at` | `TEXT` | `NULL` | IPC `ready` handshake time UTC |
| `exited_at` | `TEXT` | `NULL` | Exit timestamp UTC |
| `exit_code` | `INTEGER` | `NULL` | OS exit code |
| `stop_reason` | `TEXT` | `NULL` | `user_stop`, `restart`, `heartbeat_timeout`, `crash`, `shutdown` |
| `restart_attempt` | `INTEGER` | `NOT NULL DEFAULT 0` | Consecutive restart counter |
| `backoff_until` | `TEXT` | `NULL` | Next eligible start UTC |
| `last_heartbeat_at` | `TEXT` | `NULL` | Most recent heartbeat UTC |
| `rss_bytes` | `INTEGER` | `NULL` | Last sampled resident memory |
| `cpu_percent` | `REAL` | `NULL` | Last sampled CPU percent |

**Indexes:** `idx_agent_processes_agent_started (agent_id, started_at DESC)`, `idx_agent_processes_status`.

---

### 3.10 `agent_runs`
Individual executions initiated via console, REST, or JSON-RPC.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `agent_id` | `TEXT` | `NOT NULL REFERENCES agents(id) ON DELETE CASCADE` | Executing agent |
| `process_id` | `TEXT` | `NULL REFERENCES agent_processes(id) ON DELETE SET NULL` | Worker process handling run |
| `initiated_by` | `TEXT` | `NULL REFERENCES users(id) ON DELETE SET NULL` | Triggering user |
| `status` | `TEXT` | `NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','timed_out'))` | Run state |
| `input_text` | `TEXT` | `NOT NULL` | User prompt |
| `output_text` | `TEXT` | `NULL` | Final assistant response |
| `provider_type` | `TEXT` | `NULL` | Snapshot of provider used |
| `model` | `TEXT` | `NULL` | Snapshot of model used |
| `prompt_tokens` | `INTEGER` | `NULL` | Input tokens reported |
| `completion_tokens` | `INTEGER` | `NULL` | Output tokens reported |
| `total_tokens` | `INTEGER` | `NULL` | Total tokens reported |
| `latency_ms` | `INTEGER` | `NULL` | Wall-clock run duration |
| `error_code` | `TEXT` | `NULL` | Normalized error code |
| `error_message` | `TEXT` | `NULL` | Redacted error description |
| `cancel_requested` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1))` | Cooperative cancel flag |
| `created_at` | `TEXT` | `NOT NULL` | Queued timestamp |
| `started_at` | `TEXT` | `NULL` | Execution start |
| `completed_at` | `TEXT` | `NULL` | Terminal timestamp |

**Indexes:** `idx_agent_runs_agent_created (agent_id, created_at DESC)`, `idx_agent_runs_status`.

---

### 3.11 `agent_messages`
Conversation transcript per agent and run.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `agent_id` | `TEXT` | `NOT NULL REFERENCES agents(id) ON DELETE CASCADE` | Agent thread |
| `run_id` | `TEXT` | `NULL REFERENCES agent_runs(id) ON DELETE CASCADE` | Associated run |
| `role` | `TEXT` | `NOT NULL CHECK(role IN ('system','user','assistant','tool'))` | Message author role |
| `content` | `TEXT` | `NOT NULL` | Message body (redacted before persist) |
| `tool_name` | `TEXT` | `NULL` | Populated for `tool` messages |
| `tool_call_id` | `TEXT` | `NULL` | Tool correlation ID |
| `metadata_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Structured non-secret metadata |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |

**Indexes:** `idx_agent_messages_agent_created (agent_id, created_at ASC)`, `idx_agent_messages_run_id`.

---

### 3.12 `plugins`
Installed Python plugin descriptors. Disabled by default until explicitly approved.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Plugin identifier |
| `version` | `TEXT` | `NOT NULL` | Semantic version |
| `description` | `TEXT` | `NOT NULL DEFAULT ''` | Summary |
| `entrypoint` | `TEXT` | `NOT NULL` | Relative module path under `plugins/` |
| `manifest_json` | `TEXT` | `NOT NULL` | Validated manifest |
| `integrity_hash` | `TEXT` | `NOT NULL` | SHA-256 hash of plugin package at approval |
| `requested_permissions_json` | `TEXT` | `NOT NULL DEFAULT '[]'` | Declared capabilities |
| `status` | `TEXT` | `NOT NULL DEFAULT 'discovered' CHECK(status IN ('discovered','loaded','disabled','error'))` | Load state |
| `enabled` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK(enabled IN (0,1))` | Admin approval toggle |
| `last_error` | `TEXT` | `NULL` | Sanitized load error |
| `created_at` | `TEXT` | `NOT NULL` | Discovery time |
| `updated_at` | `TEXT` | `NOT NULL` | Last update time |

---

### 3.13 `mcp_servers`
Registered Model Context Protocol servers.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Display name |
| `transport` | `TEXT` | `NOT NULL CHECK(transport IN ('stdio','http'))` | Transport protocol |
| `endpoint` | `TEXT` | `NOT NULL` | Executable allowlist key (`stdio`) or validated URL (`http`) |
| `args_json` | `TEXT` | `NOT NULL DEFAULT '[]'` | Explicit argv array (no shell string) |
| `env_keys_json` | `TEXT` | `NOT NULL DEFAULT '[]'` | Names of variables passed to a `stdio` server (values are encrypted in `stored_secrets`) |
| `working_dir` | `TEXT` | `NULL` | Restricted cwd under data dir for `stdio` |
| `timeout_sec` | `INTEGER` | `NOT NULL DEFAULT 30 CHECK(timeout_sec >= 1 AND timeout_sec <= 300)` | Call timeout |
| `enabled` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK(enabled IN (0,1))` | Admin toggle |
| `status` | `TEXT` | `NOT NULL DEFAULT 'disconnected' CHECK(status IN ('disconnected','connecting','connected','error'))` | Connection state |
| `last_error` | `TEXT` | `NULL` | Sanitized error |
| `last_synced_at` | `TEXT` | `NULL` | Last successful tool sync |
| `created_at` | `TEXT` | `NOT NULL` | Creation timestamp |
| `updated_at` | `TEXT` | `NOT NULL` | Update timestamp |

---

### 3.14 `registered_tools`
Unified tool catalog spanning built-in tools, Python plugins, and MCP servers.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `TEXT` | `PRIMARY KEY` | UUID v4 |
| `source_type` | `TEXT` | `NOT NULL CHECK(source_type IN ('builtin','plugin','mcp'))` | Origin type |
| `source_id` | `TEXT` | `NULL` | `plugins.id` or `mcp_servers.id` (`NULL` for `builtin`) |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Canonical namespaced name (e.g., `fs.read_file`, `mcp.github.search`) |
| `description` | `TEXT` | `NOT NULL` | Tool description shown to model/UI |
| `input_schema_json` | `TEXT` | `NOT NULL` | JSON Schema for strict argument validation |
| `permission_scope` | `TEXT` | `NOT NULL` | Required permission category |
| `risk_level` | `TEXT` | `NOT NULL CHECK(risk_level IN ('low','medium','high'))` | Drives UI warnings & approval rules |
| `enabled` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))` | Global enable toggle |
| `timeout_sec` | `INTEGER` | `NOT NULL DEFAULT 30 CHECK(timeout_sec >= 1 AND timeout_sec <= 300)` | Execution timeout |
| `max_output_bytes` | `INTEGER` | `NOT NULL DEFAULT 65536` | Output truncation cap |
| `updated_at` | `TEXT` | `NOT NULL` | Sync timestamp |

**Indexes:** `idx_registered_tools_source (source_type, source_id)`.

---

### 3.15 `event_logs`
Structured operational logs and lifecycle events for the dashboard.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Monotonic cursor for pagination |
| `level` | `TEXT` | `NOT NULL CHECK(level IN ('debug','info','warning','error','critical'))` | Severity |
| `category` | `TEXT` | `NOT NULL` | `system`, `agent`, `supervisor`, `provider`, `plugin`, `mcp`, `tool`, `ws`, `run` (persisted discrete run lifecycle events) |
| `agent_id` | `TEXT` | `NULL REFERENCES agents(id) ON DELETE SET NULL` | Related agent |
| `run_id` | `TEXT` | `NULL REFERENCES agent_runs(id) ON DELETE SET NULL` | Related run |
| `source` | `TEXT` | `NOT NULL` | Logger/component name |
| `message` | `TEXT` | `NOT NULL` | Redacted summary message |
| `payload_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Redacted structured fields |
| `created_at` | `TEXT` | `NOT NULL` | Event timestamp UTC |

**Indexes:** `idx_event_logs_created_at`, `idx_event_logs_agent_id`, `idx_event_logs_level_category`.

---

### 3.16 `audit_logs`
Append-only security & administrative audit trail.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Monotonic audit sequence |
| `actor_type` | `TEXT` | `NOT NULL CHECK(actor_type IN ('user','api_token','system','supervisor'))` | Actor category |
| `actor_id` | `TEXT` | `NULL` | User or token ID |
| `action` | `TEXT` | `NOT NULL` | e.g., `auth.login_failed`, `provider.secret_updated`, `agent.started` |
| `target_type` | `TEXT` | `NOT NULL` | Resource type |
| `target_id` | `TEXT` | `NULL` | Resource identifier |
| `outcome` | `TEXT` | `NOT NULL CHECK(outcome IN ('success','denied','failure'))` | Outcome |
| `request_id` | `TEXT` | `NULL` | Correlation ID |
| `ip_address` | `TEXT` | `NULL` | Client IP |
| `metadata_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | Redacted context |
| `created_at` | `TEXT` | `NOT NULL` | Timestamp UTC |

**Indexes:** `idx_audit_logs_created_at`, `idx_audit_logs_action`, `idx_audit_logs_actor`.

---

### 3.17 `system_settings`
Typed non-secret operational settings.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `key` | `TEXT` | `PRIMARY KEY` | Setting key (e.g., `max_running_agents`, `log_retention_days`) |
| `value_json` | `TEXT` | `NOT NULL` | JSON-encoded typed value |
| `description` | `TEXT` | `NOT NULL DEFAULT ''` | UI help text |
| `updated_by` | `TEXT` | `NULL REFERENCES users(id) ON DELETE SET NULL` | Last editor |
| `updated_at` | `TEXT` | `NOT NULL` | Timestamp UTC |

---

### 3.18 `metrics_snapshots`
Reserved for system metrics. Nothing writes to it today: System Monitoring reads live values.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Sequence ID |
| `cpu_percent` | `REAL` | `NULL` | Total CPU% (`NULL` if restricted on Android) |
| `memory_used_bytes` | `INTEGER` | `NULL` | System RAM used |
| `memory_total_bytes` | `INTEGER` | `NULL` | System RAM total |
| `disk_used_bytes` | `INTEGER` | `NULL` | Data partition used |
| `disk_total_bytes` | `INTEGER` | `NULL` | Data partition total |
| `running_agents` | `INTEGER` | `NOT NULL` | Active agent count |
| `active_runs` | `INTEGER` | `NOT NULL` | Executing run count |
| `created_at` | `TEXT` | `NOT NULL` | Sample timestamp UTC |

**Index:** `idx_metrics_snapshots_created_at`.

---

## 4. Retention, Rotation & Backup Policy

- **`event_logs`:** Kept for `log_retention_days` (default 14); older rows are deleted at startup and daily.
- **`agent_processes`:** Retain latest 100 entries per agent (configurable).
- **`audit_logs`:** Retained by default (90+ days configurable); never auto-purged silently for recent security history.
- **Backups:** Use SQLite's online backup API (`sqlite3.Connection.backup()`) rather than raw file copying while WAL is active, writing to `$TERMUX_AI_OS_DATA_DIR/backups/` with mode `0600`.

---

## Migration `0002_opencode_custom_providers.sql`

Widens `provider_configs.provider_type` CHECK constraint via atomic table rebuild (`PRAGMA foreign_keys = OFF` → create `provider_configs_new` → copy all rows → drop old → rename → `PRAGMA foreign_keys = ON`) to allow:

- `openai`, `gemini`, `openrouter`, `deepseek`, `anthropic`, `opencode`, `custom`, `llamacpp`

All existing provider rows, encrypted secrets (`provider_secrets`), and agent foreign keys (`agents.provider_id`) are preserved without data loss. Non-secret provider configuration (`protocol`, `auth_mode`, `username`, `allow_loopback_http`, sanitized `custom_headers`, `manual_models`) is stored in `provider_configs.options_json`; credentials remain strictly in `provider_secrets`.

---

## Migration `0011_nvidia_provider.sql`

Rebuilds `provider_configs` the same way, in one transaction, to also allow `nvidia`. Providers, saved keys, and agents are kept.

---

## Migration `0003_agent_core.sql`

Adds 4 SQLite-native Agent Core tables without altering existing tables or rows:

- `agent_execution_profiles` — built-in (`basic-assistant`, `research-agent`, `coding-agent`, `autonomous-agent`) and custom reusable templates (never grant tool permissions).
- `agent_intelligence_configs` — per-agent JSON overrides (`memory`, `context`, `loop`, `planning`) + optional `profile_id`.
- `agent_memories` — isolated per-agent persistent memories (`working`, `short_term`, `long_term`, `episodic`, `semantic`) with importance, version, SHA-256 `content_hash` deduplication, `access_count`, and optional `expires_at` pruning.
- `agent_execution_states` — per-run persisted state (`current_phase`, `plan_json`, `completed_steps_json`, `pending_steps_json`, `memory_refs_json`, `saved_memory_refs_json`, `context_summary`, `context_metrics_json`, iteration/tool/retry/no-progress counters, `resumable`, `completion_reason`).

---

## Migration `0004_skills.sql`

Adds 2 tables without altering existing tables or rows:

- `skills` — one row per discovered skill: `id` (folder name), `description`, `source` (`bundled` | `user`), `content_hash` (SHA-256 of all files), `enabled` (default `0`), `last_error`. Skill text stays on disk.
- `agent_skills` — `(agent_id, skill_id)` assignments, removed with either parent (`ON DELETE CASCADE`).

---

## Migration `0005_conversations.sql`

Adds separate chats per agent and moves existing messages and runs into one "Earlier chat" per agent. No row is deleted.

- `agent_conversations` — `title`, `source` (`user` | `delegated`), `summary` (running notes on older messages), `updated_at` (last use).
- `agent_runs.conversation_id`, `agent_messages.conversation_id` — the chat a run or message belongs to (`ON DELETE CASCADE`).
- `agent_messages.summarized` — `1` once the chat summary covers the message. The message itself is kept.

---

## Migration `0006_memory_vectors.sql`

`agent_memory_vectors` holds one embedding per memory (`memory_id`, `model` as `<provider id>:<model>`, `content_hash`, `vector` as 32-bit floats). It stays empty unless an agent has an embedding model, and rows are deleted with their memory.

## Migration `0007_stored_secrets.sql`

`stored_secrets` holds encrypted values that belong to no provider: MCP tokens (`mcp:<server id>`), MCP variables (`mcp:<server id>:<VARIABLE>`), and web search keys. The `id` is bound into the encryption. MCP tokens saved before this migration were kept in memory only and must be entered once more.

## Migration `0008_templates_schedules.sql`

- `agent_templates`: own templates (`name` unique, `blueprint_json`).
- `agent_schedules`: tasks on a schedule, with either `every_minutes` or `daily_at`, plus the next and last run. Deleted with their agent.

## Migration `0009_system_agent.sql`

Adds `agents.is_system` (0 or 1, default 0) and a unique index that allows one system agent. `AgentRepository.list_agents`, `get_counts`, and `list_started` leave it out. Its instructions, tools, and skill are written again at every start.

## Migration `0010_system_actions.sql`

- `system_actions`: changes that the system agent proposed, with the values before and after (`before_json`, `after_json`; JSON `null` means that the target does not exist), who asked, who decided, and the `status`.
- `run_id` is not a foreign key, and deleted users leave `NULL`, so the record outlives both.
- The newest 500 are kept, and every waiting one. Text that looks like a key is never stored.

## Backup Before Updates

When an existing database has pending migrations, startup first copies it to `backups/pre-update-<time>.db`. If the copy fails, startup stops and the database is unchanged. The copy appears with the other backups in Settings; restoring it applies the migrations again. These copies are never deleted automatically.
