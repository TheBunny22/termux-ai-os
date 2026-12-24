"""SQLite repository for event logs, audit logs, and system settings."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.connection import Database, utc_now_iso
from app.security.redaction import redact_mapping, redact_text


class SystemRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def append_log(
        self,
        *,
        level: str,
        category: str,
        source: str,
        message: str,
        agent_id: str | None = None,
        run_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> int:
        safe_message = redact_text(message)
        safe_payload = redact_mapping(payload or {})
        return self._db.execute(
            """
            INSERT INTO event_logs (
                level, category, agent_id, run_id, source, message, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                level,
                category,
                agent_id,
                run_id,
                source,
                safe_message,
                json.dumps(safe_payload),
                utc_now_iso(),
            ),
        )

    def prune_logs(self, retention_days: int) -> None:
        self._db.execute(
            "DELETE FROM event_logs WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?);",
            (f"-{retention_days} days",),
        )

    def query_logs(
        self,
        *,
        level: str | None = None,
        category: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        query: str | None = None,
        before_id: int | None = None,
        limit: int = 50,
        include_system_agent: bool = False,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_system_agent:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM agents a WHERE a.is_system = 1 AND "
                "(a.id = event_logs.agent_id OR a.id = "
                "(SELECT r.agent_id FROM agent_runs r WHERE r.id = event_logs.run_id)))"
            )
        if level:
            clauses.append("level = ?")
            params.append(level)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if run_id:
            clauses.append("run_id = ?")
            params.append(run_id)
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        if query:
            # Escape SQL LIKE wildcards (% and _) so a literal search for
            # e.g. "100%" does not match every row.
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            clauses.append(
                "(LOWER(message) LIKE ? ESCAPE '\\' OR LOWER(source) LIKE ? ESCAPE '\\')"
            )
            params.extend([like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        return self._db.fetch_all(
            f"SELECT * FROM event_logs {where_sql} ORDER BY id DESC LIMIT ?;",
            tuple(params),
        )

    def append_audit(
        self,
        *,
        actor_type: str,
        actor_id: str | None,
        action: str,
        target_type: str,
        target_id: str | None,
        outcome: str,
        request_id: str | None = None,
        ip_address: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        safe_meta = redact_mapping(metadata or {})
        return self._db.execute(
            """
            INSERT INTO audit_logs (
                actor_type, actor_id, action, target_type, target_id,
                outcome, request_id, ip_address, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                actor_type,
                actor_id,
                action,
                target_type,
                target_id,
                outcome,
                request_id,
                ip_address,
                json.dumps(safe_meta),
                utc_now_iso(),
            ),
        )

    def query_audit(
        self,
        *,
        action: str | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if action:
            clauses.append("action = ?")
            params.append(action)
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        return self._db.fetch_all(
            f"SELECT * FROM audit_logs {where_sql} ORDER BY id DESC LIMIT ?;",
            tuple(params),
        )

    def get_all_settings(self) -> dict[str, Any]:
        rows = self._db.fetch_all("SELECT key, value_json FROM system_settings;")
        return {str(r["key"]): json.loads(str(r["value_json"])) for r in rows}

    def upsert_setting(
        self,
        key: str,
        value: Any,
        *,
        description: str = "",
        updated_by: str | None = None,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO system_settings (key, value_json, description, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at;
            """,
            (key, json.dumps(value), description, updated_by, utc_now_iso()),
        )

    def count_active_runs(self) -> int:
        row = self._db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM agent_runs WHERE status IN ('queued', 'running');"
        )
        return int(row["cnt"]) if row else 0
