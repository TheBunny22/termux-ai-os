-- Termux AI OS — Migration 0009: The built-in system agent of the Control page

ALTER TABLE agents ADD COLUMN is_system INTEGER NOT NULL DEFAULT 0 CHECK (is_system IN (0, 1));

-- At most one.
CREATE UNIQUE INDEX IF NOT EXISTS idx_agents_system ON agents(is_system) WHERE is_system = 1;
