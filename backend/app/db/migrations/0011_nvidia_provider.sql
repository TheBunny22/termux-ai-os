-- Termux AI OS — Migration 0011: NVIDIA as a provider type
-- SQLite cannot change a CHECK, so the table is rebuilt. Foreign keys are off meanwhile, or
-- dropping the old table would delete the saved keys.

PRAGMA foreign_keys = OFF;
BEGIN IMMEDIATE;

CREATE TABLE provider_configs_new (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    provider_type TEXT NOT NULL CHECK (
        provider_type IN (
            'openai',
            'gemini',
            'openrouter',
            'deepseek',
            'anthropic',
            'nvidia',
            'opencode',
            'custom',
            'llamacpp'
        )
    ),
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

INSERT INTO provider_configs_new (
    id, name, provider_type, base_url, default_model, enabled,
    options_json, last_test_status, last_test_at, last_test_error,
    created_at, updated_at
)
SELECT
    id, name, provider_type, base_url, default_model, enabled,
    options_json, last_test_status, last_test_at, last_test_error,
    created_at, updated_at
FROM provider_configs;

DROP TABLE provider_configs;
ALTER TABLE provider_configs_new RENAME TO provider_configs;

COMMIT;
PRAGMA foreign_keys = ON;
