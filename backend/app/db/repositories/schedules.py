"""SQLite access for agent schedules."""

from __future__ import annotations

import sqlite3

from app.db.connection import Database, utc_now_iso


class ScheduleRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list_for_agent(self, agent_id: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            "SELECT * FROM agent_schedules WHERE agent_id = ? ORDER BY created_at, id;",
            (agent_id,),
        )

    def get(self, agent_id: str, schedule_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_schedules WHERE id = ? AND agent_id = ?;",
            (schedule_id, agent_id),
        )

    def list_due(self, now: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            "SELECT * FROM agent_schedules WHERE enabled = 1 AND next_run_at <= ? "
            "ORDER BY next_run_at;",
            (now,),
        )

    def save(
        self,
        schedule_id: str,
        *,
        agent_id: str,
        name: str,
        prompt: str,
        every_minutes: int | None,
        daily_at: str | None,
        enabled: bool,
        next_run_at: str | None,
        created_by: str | None,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO agent_schedules (
                id, agent_id, name, prompt, every_minutes, daily_at,
                enabled, next_run_at, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                prompt = excluded.prompt,
                every_minutes = excluded.every_minutes,
                daily_at = excluded.daily_at,
                enabled = excluded.enabled,
                next_run_at = excluded.next_run_at,
                last_error = NULL;
            """,
            (
                schedule_id,
                agent_id,
                name,
                prompt,
                every_minutes,
                daily_at,
                1 if enabled else 0,
                next_run_at,
                created_by,
                utc_now_iso(),
            ),
        )

    def claim(self, schedule_id: str, *, was_due_at: str, next_run_at: str) -> bool:
        """Move to the next time before the work starts, so nothing runs twice."""
        with self._db.write() as conn:
            cur = conn.execute(
                "UPDATE agent_schedules SET next_run_at = ?, last_run_at = ? "
                "WHERE id = ? AND enabled = 1 AND next_run_at = ?;",
                (next_run_at, utc_now_iso(), schedule_id, was_due_at),
            )
            return cur.rowcount > 0

    def set_result(
        self,
        schedule_id: str,
        *,
        run_id: str | None = None,
        conversation_id: str | None = None,
        error: str | None = None,
    ) -> None:
        self._db.execute(
            """
            UPDATE agent_schedules SET
                last_run_id = ?, conversation_id = COALESCE(?, conversation_id), last_error = ?
            WHERE id = ?;
            """,
            (run_id, conversation_id, error, schedule_id),
        )

    def delete(self, agent_id: str, schedule_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "DELETE FROM agent_schedules WHERE id = ? AND agent_id = ?;",
                (schedule_id, agent_id),
            )
            return cur.rowcount > 0
