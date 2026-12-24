"""SQLite repository for agent chats and their running summaries."""

from __future__ import annotations

import sqlite3
import uuid

from app.db.connection import Database, utc_now_iso


class ConversationRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, agent_id: str, *, title: str = "", source: str = "user") -> sqlite3.Row:
        conversation_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_conversations (id, agent_id, title, source, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (conversation_id, agent_id, title, source, now, now),
        )
        row = self.get(agent_id, conversation_id)
        assert row is not None
        return row

    def get(self, agent_id: str, conversation_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_conversations WHERE id = ? AND agent_id = ?;",
            (conversation_id, agent_id),
        )

    def get_summary(self, conversation_id: str) -> str:
        row = self._db.fetch_one(
            "SELECT summary FROM agent_conversations WHERE id = ?;", (conversation_id,)
        )
        return str(row["summary"]) if row else ""

    def list_recent(self, agent_id: str, limit: int = 100) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM agent_conversations WHERE agent_id = ?
            ORDER BY updated_at DESC, rowid DESC LIMIT ?;
            """,
            (agent_id, limit),
        )

    def latest_user_chat(self, agent_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT * FROM agent_conversations WHERE agent_id = ? AND source = 'user'
            ORDER BY updated_at DESC, rowid DESC LIMIT 1;
            """,
            (agent_id,),
        )

    def is_empty(self, conversation_id: str) -> bool:
        return (
            self._db.fetch_one(
                "SELECT 1 FROM agent_messages WHERE conversation_id = ? LIMIT 1;",
                (conversation_id,),
            )
            is None
        )

    def record_use(self, conversation_id: str, title: str) -> None:
        """Mark a chat as the most recent one and name it after its first message."""
        self._db.execute(
            """
            UPDATE agent_conversations
            SET updated_at = ?, title = CASE WHEN title = '' THEN ? ELSE title END
            WHERE id = ?;
            """,
            (utc_now_iso(), title, conversation_id),
        )

    def rename(self, conversation_id: str, title: str) -> None:
        self._db.execute(
            "UPDATE agent_conversations SET title = ? WHERE id = ?;", (title, conversation_id)
        )

    def delete_idle(self, conversation_id: str) -> bool:
        """Delete a chat with its runs and messages, unless a run is still active in it."""
        with self._db.write() as conn:
            cur = conn.execute(
                """
                DELETE FROM agent_conversations WHERE id = ? AND NOT EXISTS (
                    SELECT 1 FROM agent_runs
                    WHERE conversation_id = ? AND status IN ('queued', 'running')
                );
                """,
                (conversation_id, conversation_id),
            )
            return cur.rowcount > 0

    def delete_empty(self, conversation_id: str) -> None:
        self._db.execute(
            """
            DELETE FROM agent_conversations WHERE id = ?
            AND NOT EXISTS (SELECT 1 FROM agent_runs WHERE conversation_id = ?)
            AND NOT EXISTS (SELECT 1 FROM agent_messages WHERE conversation_id = ?);
            """,
            (conversation_id, conversation_id, conversation_id),
        )

    def unsummarized_messages(self, conversation_id: str, limit: int = 400) -> list[sqlite3.Row]:
        """The newest messages the summary does not cover yet, in chronological order."""
        rows = self._db.fetch_all(
            """
            SELECT * FROM agent_messages WHERE conversation_id = ? AND summarized = 0
            ORDER BY created_at DESC, rowid DESC LIMIT ?;
            """,
            (conversation_id, limit),
        )
        rows.reverse()
        return rows

    def save_summary(self, conversation_id: str, summary: str, last_message_id: str) -> None:
        """Store the summary and mark every message up to ``last_message_id`` as covered."""
        with self._db.write() as conn:
            conn.execute(
                "UPDATE agent_conversations SET summary = ? WHERE id = ?;",
                (summary, conversation_id),
            )
            conn.execute(
                """
                UPDATE agent_messages SET summarized = 1
                WHERE conversation_id = ?
                AND rowid <= (SELECT rowid FROM agent_messages WHERE id = ?);
                """,
                (conversation_id, last_message_id),
            )
