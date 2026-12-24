-- Termux AI OS — Migration 0006: Memory embeddings for search by meaning
-- One vector per memory. `model` is "<provider id>:<model>", and `content_hash` marks vectors
-- made from an older version of the text, so both kinds of outdated vector are ignored.

CREATE TABLE IF NOT EXISTS agent_memory_vectors (
    memory_id TEXT PRIMARY KEY REFERENCES agent_memories(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    vector BLOB NOT NULL
);
