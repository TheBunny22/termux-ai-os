-- Termux AI OS — Migration 0008: Own agent templates, and tasks agents do on a schedule

CREATE TABLE IF NOT EXISTS agent_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    blueprint_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_schedules (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    prompt TEXT NOT NULL,
    every_minutes INTEGER NULL CHECK (every_minutes >= 5),
    daily_at TEXT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    conversation_id TEXT NULL REFERENCES agent_conversations(id) ON DELETE SET NULL,
    next_run_at TEXT NULL,
    last_run_at TEXT NULL,
    last_run_id TEXT NULL REFERENCES agent_runs(id) ON DELETE SET NULL,
    last_error TEXT NULL,
    created_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    CHECK ((every_minutes IS NULL) <> (daily_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_agent_schedules_due ON agent_schedules(enabled, next_run_at);
CREATE INDEX IF NOT EXISTS idx_agent_schedules_agent ON agent_schedules(agent_id);
