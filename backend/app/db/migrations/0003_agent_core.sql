-- Termux AI OS — Migration 0003: Agent Core Infrastructure
-- Adds persistent memory, execution profiles, per-agent intelligence config,
-- and per-run execution state/context persistence. Preserves all existing rows.

CREATE TABLE IF NOT EXISTS agent_execution_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    config_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_intelligence_configs (
    agent_id TEXT PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    profile_id TEXT NULL REFERENCES agent_execution_profiles(id) ON DELETE SET NULL,
    config_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_memories (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    run_id TEXT NULL REFERENCES agent_runs(id) ON DELETE SET NULL,
    user_id TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    memory_type TEXT NOT NULL CHECK (
        memory_type IN ('working', 'short_term', 'long_term', 'episodic', 'semantic')
    ),
    content TEXT NOT NULL,
    summary TEXT NULL,
    source_ref TEXT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    importance REAL NOT NULL DEFAULT 0.5 CHECK (importance >= 0.0 AND importance <= 1.0),
    content_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    access_count INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_memories_agent_type
    ON agent_memories(agent_id, memory_type, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_memories_hash
    ON agent_memories(agent_id, content_hash);
CREATE INDEX IF NOT EXISTS idx_agent_memories_expires
    ON agent_memories(expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS agent_execution_states (
    run_id TEXT PRIMARY KEY REFERENCES agent_runs(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    current_phase TEXT NOT NULL,
    current_task TEXT NOT NULL DEFAULT '',
    plan_json TEXT NOT NULL DEFAULT '[]',
    completed_steps_json TEXT NOT NULL DEFAULT '[]',
    pending_steps_json TEXT NOT NULL DEFAULT '[]',
    memory_refs_json TEXT NOT NULL DEFAULT '[]',
    saved_memory_refs_json TEXT NOT NULL DEFAULT '[]',
    context_summary TEXT NULL,
    context_metrics_json TEXT NOT NULL DEFAULT '{}',
    iteration_count INTEGER NOT NULL DEFAULT 0,
    tool_call_count INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    no_progress_count INTEGER NOT NULL DEFAULT 0,
    resumable INTEGER NOT NULL DEFAULT 0 CHECK (resumable IN (0, 1)),
    last_successful_op TEXT NULL,
    completion_reason TEXT NULL,
    error_info TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_exec_states_agent
    ON agent_execution_states(agent_id, updated_at DESC);

INSERT OR IGNORE INTO agent_execution_profiles (
    id, name, description, is_builtin, config_json, created_at, updated_at
) VALUES
(
    'basic-assistant',
    'Basic Assistant',
    'Minimal planning, bounded short-term memory, low iteration budget.',
    1,
    '{"memory":{"enabled":true,"types":["working","short_term"],"max_entries":100,"retrieval_limit":4,"importance_threshold":0.3,"auto_extract":false,"auto_summarize":false,"retention_days":7},"context":{"context_window":16000,"max_output_tokens":1024,"system_reserve":1500,"tool_reserve":1000,"memory_reserve":1500,"history_budget":6000,"safety_margin":1000,"auto_compact":true},"loop":{"max_iterations":4,"max_tool_calls":4,"max_repeated_calls":2,"max_consecutive_failures":2,"max_retries":1,"no_progress_threshold":2,"timeout_sec":90,"parallel_tools":false},"planning":{"enabled":false,"max_steps":4,"allow_replan":false}}',
    '2026-12-21T00:00:00Z',
    '2026-12-21T00:00:00Z'
),
(
    'research-agent',
    'Research Agent',
    'Long-term & episodic memory, structured planning, controlled research iterations.',
    1,
    '{"memory":{"enabled":true,"types":["working","short_term","long_term","episodic","semantic"],"max_entries":500,"retrieval_limit":8,"importance_threshold":0.3,"auto_extract":true,"auto_summarize":true,"retention_days":90},"context":{"context_window":32000,"max_output_tokens":2048,"system_reserve":2000,"tool_reserve":2500,"memory_reserve":3500,"history_budget":10000,"safety_margin":2000,"auto_compact":true},"loop":{"max_iterations":8,"max_tool_calls":8,"max_repeated_calls":2,"max_consecutive_failures":2,"max_retries":1,"no_progress_threshold":2,"timeout_sec":180,"parallel_tools":false},"planning":{"enabled":true,"max_steps":7,"allow_replan":true}}',
    '2026-12-21T00:00:00Z',
    '2026-12-21T00:00:00Z'
),
(
    'coding-agent',
    'Coding Agent',
    'Project-scoped memory, step tracking, higher execution budget for verification.',
    1,
    '{"memory":{"enabled":true,"types":["working","short_term","long_term","episodic"],"max_entries":400,"retrieval_limit":6,"importance_threshold":0.35,"auto_extract":true,"auto_summarize":true,"retention_days":60},"context":{"context_window":32000,"max_output_tokens":2048,"system_reserve":2000,"tool_reserve":2500,"memory_reserve":3000,"history_budget":12000,"safety_margin":2000,"auto_compact":true},"loop":{"max_iterations":10,"max_tool_calls":10,"max_repeated_calls":2,"max_consecutive_failures":2,"max_retries":1,"no_progress_threshold":3,"timeout_sec":240,"parallel_tools":false},"planning":{"enabled":true,"max_steps":8,"allow_replan":true}}',
    '2026-12-21T00:00:00Z',
    '2026-12-21T00:00:00Z'
),
(
    'autonomous-agent',
    'Autonomous Agent',
    'Extended memory, replanning, strict stopping & loop safeguards (never bypasses permissions).',
    1,
    '{"memory":{"enabled":true,"types":["working","short_term","long_term","episodic","semantic"],"max_entries":800,"retrieval_limit":10,"importance_threshold":0.25,"auto_extract":true,"auto_summarize":true,"retention_days":120},"context":{"context_window":64000,"max_output_tokens":4096,"system_reserve":2500,"tool_reserve":3000,"memory_reserve":5000,"history_budget":20000,"safety_margin":3000,"auto_compact":true},"loop":{"max_iterations":12,"max_tool_calls":12,"max_repeated_calls":2,"max_consecutive_failures":2,"max_retries":2,"no_progress_threshold":2,"timeout_sec":300,"parallel_tools":false},"planning":{"enabled":true,"max_steps":10,"allow_replan":true}}',
    '2026-12-21T00:00:00Z',
    '2026-12-21T00:00:00Z'
);
