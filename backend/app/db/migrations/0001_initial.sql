-- Termux AI OS — Initial Schema Migration (0001_initial.sql)
-- Matches docs/DATABASE_DESIGN.md (18 normalized SQLite tables)

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'operator', 'viewer')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    failed_login_count INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NULL,
    last_login_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token_hash TEXT NOT NULL,
    user_agent TEXT NULL,
    ip_address TEXT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    revoked_at TEXT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS api_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    token_prefix TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    scopes_json TEXT NOT NULL,
    expires_at TEXT NULL,
    last_used_at TEXT NULL,
    revoked_at TEXT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_tokens_user_id ON api_tokens(user_id);

CREATE TABLE IF NOT EXISTS provider_configs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    provider_type TEXT NOT NULL CHECK (provider_type IN ('openai', 'gemini', 'openrouter', 'deepseek', 'llamacpp')),
    base_url TEXT NOT NULL,
    default_model TEXT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    options_json TEXT NOT NULL DEFAULT '{}',
    last_test_status TEXT NOT NULL DEFAULT 'untested' CHECK (last_test_status IN ('untested', 'ok', 'error')),
    last_test_at TEXT NULL,
    last_test_error TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_secrets (
    provider_id TEXT PRIMARY KEY REFERENCES provider_configs(id) ON DELETE CASCADE,
    ciphertext BLOB NOT NULL,
    nonce BLOB NOT NULL,
    key_version INTEGER NOT NULL DEFAULT 1,
    masked_hint TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    provider_id TEXT NULL REFERENCES provider_configs(id) ON DELETE SET NULL,
    model TEXT NOT NULL,
    system_prompt TEXT NOT NULL DEFAULT '',
    lifecycle_state TEXT NOT NULL DEFAULT 'created' CHECK (
        lifecycle_state IN ('created', 'starting', 'running', 'stopping', 'stopped', 'restarting', 'crashed', 'error', 'disabled')
    ),
    desired_state TEXT NOT NULL DEFAULT 'stopped' CHECK (desired_state IN ('running', 'stopped', 'disabled')),
    restart_policy TEXT NOT NULL DEFAULT 'on_failure' CHECK (restart_policy IN ('never', 'on_failure', 'always')),
    max_restarts INTEGER NOT NULL DEFAULT 5 CHECK (max_restarts >= 0 AND max_restarts <= 50),
    heartbeat_interval_sec INTEGER NOT NULL DEFAULT 10 CHECK (heartbeat_interval_sec >= 2 AND heartbeat_interval_sec <= 120),
    max_concurrent_runs INTEGER NOT NULL DEFAULT 1 CHECK (max_concurrent_runs >= 1 AND max_concurrent_runs <= 10),
    workspace_dir TEXT NOT NULL,
    parameters_json TEXT NOT NULL DEFAULT '{}',
    last_error TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agents_lifecycle_state ON agents(lifecycle_state);
CREATE INDEX IF NOT EXISTS idx_agents_provider_id ON agents(provider_id);

CREATE TABLE IF NOT EXISTS agent_permissions (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('tool', 'plugin', 'mcp_server', 'workspace_path')),
    resource_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('invoke', 'read', 'write')),
    allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
    constraints_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (agent_id, scope_type, resource_id, action)
);

CREATE TABLE IF NOT EXISTS agent_processes (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    pid INTEGER NULL,
    status TEXT NOT NULL CHECK (status IN ('starting', 'running', 'stopping', 'exited', 'crashed', 'killed')),
    started_at TEXT NOT NULL,
    ready_at TEXT NULL,
    exited_at TEXT NULL,
    exit_code INTEGER NULL,
    stop_reason TEXT NULL,
    restart_attempt INTEGER NOT NULL DEFAULT 0,
    backoff_until TEXT NULL,
    last_heartbeat_at TEXT NULL,
    rss_bytes INTEGER NULL,
    cpu_percent REAL NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_processes_agent_started ON agent_processes(agent_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_processes_status ON agent_processes(status);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    process_id TEXT NULL REFERENCES agent_processes(id) ON DELETE SET NULL,
    initiated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'timed_out')),
    input_text TEXT NOT NULL,
    output_text TEXT NULL,
    provider_type TEXT NULL,
    model TEXT NULL,
    prompt_tokens INTEGER NULL,
    completion_tokens INTEGER NULL,
    total_tokens INTEGER NULL,
    latency_ms INTEGER NULL,
    error_code TEXT NULL,
    error_message TEXT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    created_at TEXT NOT NULL,
    started_at TEXT NULL,
    completed_at TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_agent_created ON agent_runs(agent_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_status ON agent_runs(status);

CREATE TABLE IF NOT EXISTS agent_messages (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    run_id TEXT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    tool_name TEXT NULL,
    tool_call_id TEXT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_messages_agent_created ON agent_messages(agent_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_agent_messages_run_id ON agent_messages(run_id);

CREATE TABLE IF NOT EXISTS plugins (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    version TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    entrypoint TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    integrity_hash TEXT NOT NULL,
    requested_permissions_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'discovered' CHECK (status IN ('discovered', 'loaded', 'disabled', 'error')),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    last_error TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    transport TEXT NOT NULL CHECK (transport IN ('stdio', 'http')),
    endpoint TEXT NOT NULL,
    args_json TEXT NOT NULL DEFAULT '[]',
    env_keys_json TEXT NOT NULL DEFAULT '[]',
    working_dir TEXT NULL,
    timeout_sec INTEGER NOT NULL DEFAULT 30 CHECK (timeout_sec >= 1 AND timeout_sec <= 300),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'disconnected' CHECK (status IN ('disconnected', 'connecting', 'connected', 'error')),
    last_error TEXT NULL,
    last_synced_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS registered_tools (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL CHECK (source_type IN ('builtin', 'plugin', 'mcp')),
    source_id TEXT NULL,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    input_schema_json TEXT NOT NULL,
    permission_scope TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK (risk_level IN ('low', 'medium', 'high')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    timeout_sec INTEGER NOT NULL DEFAULT 30 CHECK (timeout_sec >= 1 AND timeout_sec <= 300),
    max_output_bytes INTEGER NOT NULL DEFAULT 65536,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_registered_tools_source ON registered_tools(source_type, source_id);

CREATE TABLE IF NOT EXISTS event_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL CHECK (level IN ('debug', 'info', 'warning', 'error', 'critical')),
    category TEXT NOT NULL,
    agent_id TEXT NULL REFERENCES agents(id) ON DELETE SET NULL,
    run_id TEXT NULL REFERENCES agent_runs(id) ON DELETE SET NULL,
    source TEXT NOT NULL,
    message TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_logs_created_at ON event_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_event_logs_agent_id ON event_logs(agent_id);
CREATE INDEX IF NOT EXISTS idx_event_logs_level_category ON event_logs(level, category);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('user', 'api_token', 'system', 'supervisor')),
    actor_id TEXT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied', 'failure')),
    request_id TEXT NULL,
    ip_address TEXT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action);
CREATE INDEX IF NOT EXISTS idx_audit_logs_actor ON audit_logs(actor_type, actor_id);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    updated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metrics_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cpu_percent REAL NULL,
    memory_used_bytes INTEGER NULL,
    memory_total_bytes INTEGER NULL,
    disk_used_bytes INTEGER NULL,
    disk_total_bytes INTEGER NULL,
    running_agents INTEGER NOT NULL,
    active_runs INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_metrics_snapshots_created_at ON metrics_snapshots(created_at);
