-- Termux AI OS — Migration 0005: Separate chats per agent
-- Each chat keeps its own history and a running summary of the messages that no longer fit
-- the context window. Existing messages move into one "Earlier chat" per agent.

CREATE TABLE IF NOT EXISTS agent_conversations (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user', 'delegated')),
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_conversations_agent
    ON agent_conversations(agent_id, updated_at DESC);

ALTER TABLE agent_runs ADD COLUMN conversation_id TEXT NULL
    REFERENCES agent_conversations(id) ON DELETE CASCADE;
ALTER TABLE agent_messages ADD COLUMN conversation_id TEXT NULL
    REFERENCES agent_conversations(id) ON DELETE CASCADE;
ALTER TABLE agent_messages ADD COLUMN summarized INTEGER NOT NULL DEFAULT 0
    CHECK (summarized IN (0, 1));

INSERT INTO agent_conversations (id, agent_id, title, created_at, updated_at)
SELECT lower(hex(randomblob(16))), agent_id, 'Earlier chat', MIN(created_at), MAX(created_at)
FROM (
    SELECT agent_id, created_at FROM agent_messages
    UNION ALL
    SELECT agent_id, created_at FROM agent_runs
)
GROUP BY agent_id;

UPDATE agent_runs SET conversation_id =
    (SELECT c.id FROM agent_conversations c WHERE c.agent_id = agent_runs.agent_id);
UPDATE agent_messages SET conversation_id =
    (SELECT c.id FROM agent_conversations c WHERE c.agent_id = agent_messages.agent_id);

CREATE INDEX IF NOT EXISTS idx_agent_messages_conversation
    ON agent_messages(conversation_id, summarized, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_runs_conversation
    ON agent_runs(conversation_id, created_at DESC);
