"""SQLite access for changes proposed by the system agent."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.connection import Database, utc_now_iso

_KEEP = 500


class SystemActionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def get(self, action_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM system_actions WHERE id = ?;", (action_id,))

    def list_recent(self, limit: int) -> list[sqlite3.Row]:
        """Waiting ones first, then the newest."""
        return self._db.fetch_all(
            "SELECT * FROM system_actions "
            "ORDER BY status = 'pending' DESC, created_at DESC, rowid DESC LIMIT ?;",
            (limit,),
        )

    def list_unfinished(self) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            "SELECT * FROM system_actions WHERE status IN ('applying', 'undoing');"
        )

    def add(
        self,
        *,
        action_id: str,
        run_id: str | None,
        requested_by: str,
        tool_name: str,
        target_type: str,
        target_id: str,
        title: str,
        notes: list[str],
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        undoable: bool,
        max_pending: int,
    ) -> bool:
        """Store a proposal in place of an older one for the same target. False when full."""
        now = utc_now_iso()
        with self._db.write() as conn:
            conn.execute(
                "UPDATE system_actions SET status = 'expired', decided_at = ?, "
                "error = 'Replaced by a newer proposal.' "
                "WHERE status = 'pending' AND tool_name = ? AND target_type = ? AND target_id = ?;",
                (now, tool_name, target_type, target_id),
            )
            waiting = conn.execute(
                "SELECT COUNT(*) FROM system_actions WHERE status = 'pending';"
            ).fetchone()[0]
            if waiting >= max_pending:
                return False
            conn.execute(
                """
                INSERT INTO system_actions (
                    id, run_id, requested_by, tool_name, target_type, target_id, title,
                    notes_json, before_json, after_json, undoable, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    action_id,
                    run_id,
                    requested_by,
                    tool_name,
                    target_type,
                    target_id,
                    title,
                    json.dumps(notes),
                    json.dumps(before),
                    json.dumps(after),
                    1 if undoable else 0,
                    now,
                ),
            )
            conn.execute(
                "DELETE FROM system_actions WHERE status != 'pending' AND id NOT IN ("
                "SELECT id FROM system_actions ORDER BY created_at DESC, rowid DESC LIMIT ?);",
                (_KEEP,),
            )
        return True

    def move(
        self,
        action_id: str,
        old: str,
        new: str,
        *,
        decided_by: str | None = None,
        error: str | None = None,
        target_id: str | None = None,
        after: dict[str, Any] | None = None,
    ) -> bool:
        """Change the status only if it is still ``old``, so that nothing happens twice."""
        now = utc_now_iso()
        with self._db.write() as conn:
            cursor = conn.execute(
                """
                UPDATE system_actions SET
                    status = ?, error = ?,
                    decided_by = COALESCE(?, decided_by),
                    decided_at = CASE WHEN ? = 'pending' THEN ? ELSE decided_at END,
                    applied_at = CASE WHEN ? = 'applied' THEN COALESCE(applied_at, ?)
                                      ELSE applied_at END,
                    target_id = COALESCE(?, target_id),
                    after_json = COALESCE(?, after_json)
                WHERE id = ? AND status = ?;
                """,
                (
                    new,
                    error,
                    decided_by,
                    old,
                    now,
                    new,
                    now,
                    target_id,
                    json.dumps(after) if after is not None else None,
                    action_id,
                    old,
                ),
            )
            return cursor.rowcount == 1

    def expire(self, created_before: str) -> None:
        self._db.execute(
            "UPDATE system_actions SET status = 'expired', decided_at = ?, "
            "error = 'Nobody answered in time.' WHERE status = 'pending' AND created_at < ?;",
            (utc_now_iso(), created_before),
        )
