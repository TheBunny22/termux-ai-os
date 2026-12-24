"""SQLite repository for skills and their agent assignments."""

from __future__ import annotations

import sqlite3
import uuid

from app.db.connection import Database, utc_now_iso


class SkillRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list_skills(self) -> list[sqlite3.Row]:
        return self._db.fetch_all("SELECT * FROM skills ORDER BY id;")

    def get_skill(self, skill_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM skills WHERE id = ?;", (skill_id,))

    def upsert_skill(
        self, *, skill_id: str, description: str, source: str, content_hash: str
    ) -> None:
        """Record a scanned skill. Changed content always loses its approval."""
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO skills (id, description, source, content_hash, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (id) DO UPDATE SET
                enabled = CASE
                    WHEN content_hash = excluded.content_hash AND source = excluded.source
                    THEN enabled ELSE 0 END,
                description = excluded.description,
                source = excluded.source,
                content_hash = excluded.content_hash,
                last_error = NULL,
                updated_at = excluded.updated_at;
            """,
            (skill_id, description, source, content_hash, now, now),
        )

    def set_enabled(self, skill_id: str, enabled: bool) -> None:
        self._db.execute(
            "UPDATE skills SET enabled = ?, last_error = NULL, updated_at = ? WHERE id = ?;",
            (1 if enabled else 0, utc_now_iso(), skill_id),
        )

    def disable_with_error(self, skill_id: str, error: str) -> None:
        self._db.execute(
            "UPDATE skills SET enabled = 0, last_error = ?, updated_at = ? WHERE id = ?;",
            (error[:300], utc_now_iso(), skill_id),
        )

    def list_agent_skills(self, agent_id: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT s.* FROM skills s JOIN agent_skills a ON a.skill_id = s.id
            WHERE a.agent_id = ? ORDER BY s.id;
            """,
            (agent_id,),
        )

    def replace_agent_skills(self, agent_id: str, skill_ids: list[str], *, tool_name: str) -> None:
        """Set assignments and the matching grant for the skill reader tool atomically."""
        now = utc_now_iso()
        with self._db.write() as conn:
            conn.execute("DELETE FROM agent_skills WHERE agent_id = ?;", (agent_id,))
            conn.executemany(
                "INSERT INTO agent_skills (agent_id, skill_id, created_at) VALUES (?, ?, ?);",
                [(agent_id, skill_id, now) for skill_id in skill_ids],
            )
            conn.execute(
                """
                INSERT INTO agent_permissions (
                    id, agent_id, scope_type, resource_id, action,
                    allowed, constraints_json, created_at
                ) VALUES (?, ?, 'tool', ?, 'invoke', ?, '{}', ?)
                ON CONFLICT (agent_id, scope_type, resource_id, action)
                DO UPDATE SET allowed = excluded.allowed;
                """,
                (str(uuid.uuid4()), agent_id, tool_name, 1 if skill_ids else 0, now),
            )
