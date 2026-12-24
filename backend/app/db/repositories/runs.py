"""SQLite repository for agent execution runs and conversation messages."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import Database, utc_now_iso
from app.security.redaction import redact_mapping, redact_text


class RunRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def tokens_used_since(self, since: str, agent_id: str | None = None) -> int:
        """Tokens of finished runs. Without a provider count, about 4 characters are 1 token."""
        row = self._db.fetch_one(
            """
            SELECT COALESCE(SUM(COALESCE(
                total_tokens,
                prompt_tokens + completion_tokens,
                (LENGTH(input_text) + LENGTH(COALESCE(output_text, ''))) / 4
            )), 0) AS used
            FROM agent_runs
            WHERE created_at >= ? AND completed_at IS NOT NULL
              AND (? IS NULL OR agent_id = ?);
            """,
            (since, agent_id, agent_id),
        )
        return int(row["used"]) if row else 0

    def create_run(
        self,
        *,
        run_id: str,
        agent_id: str,
        initiated_by: str | None,
        input_text: str,
        provider_type: str | None,
        model: str | None,
        max_concurrent: int | None = None,
        conversation_id: str | None = None,
    ) -> sqlite3.Row | None:
        with self._db.write() as conn:
            if max_concurrent is not None:
                cnt = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM agent_runs
                    WHERE agent_id = ? AND status IN ('queued', 'running');
                    """,
                    (agent_id,),
                ).fetchone()
                if int(cnt["cnt"]) >= max_concurrent:
                    return None
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id, agent_id, process_id, initiated_by, status, input_text,
                    provider_type, model, cancel_requested, created_at, conversation_id
                ) VALUES (?, ?, NULL, ?, 'queued', ?, ?, ?, 0, ?, ?);
                """,
                (
                    run_id,
                    agent_id,
                    initiated_by,
                    redact_text(input_text),
                    provider_type,
                    model,
                    now,
                    conversation_id,
                ),
            )
        row = self.get_run(run_id)
        assert row is not None
        return row

    def get_run(self, run_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM agent_runs WHERE id = ?;", (run_id,))

    def list_runs(
        self, agent_id: str, limit: int = 50, *, conversation_id: str | None = None
    ) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM agent_runs
            WHERE agent_id = ? AND (? IS NULL OR conversation_id = ?)
            ORDER BY created_at DESC LIMIT ?;
            """,
            (agent_id, conversation_id, conversation_id, limit),
        )

    def active_run_ids(self, agent_id: str) -> list[str]:
        rows = self._db.fetch_all(
            "SELECT id FROM agent_runs WHERE agent_id = ? AND status IN ('queued', 'running');",
            (agent_id,),
        )
        return [str(r["id"]) for r in rows]

    def mark_running(self, run_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs SET status = 'running', started_at = ?
                WHERE id = ? AND status = 'queued';
                """,
                (utc_now_iso(), run_id),
            )
            return cur.rowcount > 0

    def reconcile_orphaned_runs(self) -> int:
        """Mark stale queued/running rows from an abrupt shutdown as failed."""
        now = utc_now_iso()
        with self._db.write() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs
                SET status = 'failed',
                    error_code = 'CONTROL_PLANE_RESTART',
                    error_message = 'Control plane restarted while this run was active.',
                    completed_at = ?
                WHERE status IN ('queued', 'running');
                """,
                (now,),
            )
            return cur.rowcount

    def request_cancel(self, run_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs SET cancel_requested = 1
                WHERE id = ? AND status IN ('queued', 'running');
                """,
                (run_id,),
            )
            return cur.rowcount > 0

    def is_cancel_requested(self, run_id: str) -> bool:
        row = self._db.fetch_one("SELECT cancel_requested FROM agent_runs WHERE id = ?;", (run_id,))
        return bool(row and row["cancel_requested"])

    def complete_run(
        self,
        run_id: str,
        *,
        status: str,
        output_text: str | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        latency_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        """Transition an active run to a terminal status (never overwrites terminal state)."""
        with self._db.write() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs
                SET status = ?, output_text = ?, prompt_tokens = ?, completion_tokens = ?,
                    total_tokens = ?, latency_ms = ?, error_code = ?, error_message = ?,
                    completed_at = ?
                WHERE id = ? AND status IN ('queued', 'running');
                """,
                (
                    status,
                    redact_text(output_text) if output_text is not None else None,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    latency_ms,
                    error_code,
                    redact_text(error_message) if error_message else None,
                    utc_now_iso(),
                    run_id,
                ),
            )
            return cur.rowcount > 0

    def append_message(
        self,
        *,
        agent_id: str,
        run_id: str | None,
        role: str,
        content: str,
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> sqlite3.Row:
        """Store a message in the chat its run belongs to."""
        msg_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_messages (
                id, agent_id, run_id, role, content, tool_name, tool_call_id,
                metadata_json, created_at, conversation_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,
                      (SELECT conversation_id FROM agent_runs WHERE id = ?));
            """,
            (
                msg_id,
                agent_id,
                run_id,
                role,
                redact_text(content),
                tool_name,
                tool_call_id,
                json.dumps(redact_mapping(metadata or {})),
                now,
                run_id,
            ),
        )
        row = self._db.fetch_one("SELECT * FROM agent_messages WHERE id = ?;", (msg_id,))
        assert row is not None
        return row

    def list_messages(
        self, agent_id: str, limit: int = 100, *, conversation_id: str | None = None
    ) -> list[sqlite3.Row]:
        """Return the most recent ``limit`` messages in chronological order."""
        rows = self._db.fetch_all(
            """
            SELECT * FROM agent_messages
            WHERE agent_id = ? AND (? IS NULL OR conversation_id = ?)
            ORDER BY created_at DESC, rowid DESC LIMIT ?;
            """,
            (agent_id, conversation_id, conversation_id, limit),
        )
        rows.reverse()
        return rows
