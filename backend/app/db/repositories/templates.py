"""SQLite access for the user's own agent templates."""

from __future__ import annotations

import sqlite3

from app.db.connection import Database, utc_now_iso


class TemplateRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list_all(self) -> list[sqlite3.Row]:
        return self._db.fetch_all("SELECT * FROM agent_templates ORDER BY name COLLATE NOCASE;")

    def create(self, template_id: str, name: str, blueprint_json: str) -> bool:
        """Return False when the name is taken."""
        try:
            self._db.execute(
                "INSERT INTO agent_templates (id, name, blueprint_json, created_at) "
                "VALUES (?, ?, ?, ?);",
                (template_id, name, blueprint_json, utc_now_iso()),
            )
        except sqlite3.IntegrityError:
            return False
        return True

    def delete(self, template_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute("DELETE FROM agent_templates WHERE id = ?;", (template_id,))
            return cur.rowcount > 0
