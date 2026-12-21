-- Widen provider_configs.provider_type CHECK constraint to support
-- anthropic, opencode, and custom providers while preserving all existing rows.

PRAGMA foreign_keys = OFF;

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

PRAGMA foreign_keys = ON;
