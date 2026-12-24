-- Termux AI OS — Migration 0007: Encrypted secrets that belong to no provider
-- `id` says what the secret is for ("mcp:<server id>", "mcp:<server id>:<VARIABLE>") and is
-- bound into the encryption, so a value cannot be moved to another row.

CREATE TABLE IF NOT EXISTS stored_secrets (
    id TEXT PRIMARY KEY,
    ciphertext BLOB NOT NULL,
    nonce BLOB NOT NULL,
    key_version INTEGER NOT NULL DEFAULT 1,
    masked_hint TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
