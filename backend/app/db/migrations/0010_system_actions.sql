-- Termux AI OS — Migration 0010: Changes the system agent proposes and an administrator decides

CREATE TABLE IF NOT EXISTS system_actions (
    id TEXT PRIMARY KEY,
    -- Not a foreign key: the record outlives the chat it came from.
    run_id TEXT NULL,
    requested_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    decided_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL,
    tool_name TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    title TEXT NOT NULL,
    notes_json TEXT NOT NULL DEFAULT '[]',
    -- JSON null means the target does not exist: before creating it, or after removing it.
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    undoable INTEGER NOT NULL DEFAULT 0 CHECK (undoable IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'applying', 'applied', 'refused', 'expired', 'failed', 'unknown',
        'undoing', 'undone'
    )),
    error TEXT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT NULL,
    applied_at TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_system_actions_status ON system_actions(status, created_at);
