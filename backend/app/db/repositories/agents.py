"""SQLite repository for agents, permissions, and process history."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import Database, utc_now_iso


class AgentRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list_agents(
        self,
        *,
        state: str | None = None,
        provider_id: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if state:
            clauses.append("lifecycle_state = ?")
            params.append(state)
        if provider_id:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        if query:
            clauses.append("(LOWER(name) LIKE ? OR LOWER(slug) LIKE ? OR LOWER(model) LIKE ?)")
            like = f"%{query.lower()}%"
            params.extend([like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])
        return self._db.fetch_all(
            f"SELECT * FROM agents {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?;",
            tuple(params),
        )

    def get_agent(self, agent_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM agents WHERE id = ?;", (agent_id,))

    def get_by_slug(self, slug: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT id FROM agents WHERE slug = ?;", (slug,))

    def create_agent(
        self,
        *,
        agent_id: str,
        slug: str,
        name: str,
        description: str,
        provider_id: str | None,
        model: str,
        system_prompt: str,
        restart_policy: str,
        max_restarts: int,
        heartbeat_interval_sec: int,
        max_concurrent_runs: int,
        workspace_dir: str,
        parameters: dict[str, Any],
    ) -> sqlite3.Row:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agents (
                id, slug, name, description, provider_id, model, system_prompt,
                lifecycle_state, desired_state, restart_policy, max_restarts,
                heartbeat_interval_sec, max_concurrent_runs, workspace_dir,
                parameters_json, last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'created', 'stopped', ?, ?, ?, ?, ?, ?, NULL, ?, ?);
            """,
            (
                agent_id,
                slug,
                name,
                description,
                provider_id,
                model,
                system_prompt,
                restart_policy,
                max_restarts,
                heartbeat_interval_sec,
                max_concurrent_runs,
                workspace_dir,
                json.dumps(parameters),
                now,
                now,
            ),
        )
        row = self.get_agent(agent_id)
        assert row is not None
        return row

    def update_agent(
        self,
        agent_id: str,
        *,
        slug: str,
        name: str,
        description: str,
        provider_id: str | None,
        model: str,
        system_prompt: str,
        restart_policy: str,
        max_restarts: int,
        heartbeat_interval_sec: int,
        max_concurrent_runs: int,
        parameters: dict[str, Any],
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE agents
            SET slug = ?, name = ?, description = ?, provider_id = ?, model = ?,
                system_prompt = ?, restart_policy = ?, max_restarts = ?,
                heartbeat_interval_sec = ?, max_concurrent_runs = ?,
                parameters_json = ?, updated_at = ?
            WHERE id = ?;
            """,
            (
                slug,
                name,
                description,
                provider_id,
                model,
                system_prompt,
                restart_policy,
                max_restarts,
                heartbeat_interval_sec,
                max_concurrent_runs,
                json.dumps(parameters),
                utc_now_iso(),
                agent_id,
            ),
        )
        return self.get_agent(agent_id)

    def set_states(
        self,
        agent_id: str,
        lifecycle_state: str,
        desired_state: str,
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE agents SET lifecycle_state = ?, desired_state = ?, updated_at = ?
            WHERE id = ?;
            """,
            (lifecycle_state, desired_state, utc_now_iso(), agent_id),
        )
        return self.get_agent(agent_id)

    def delete_agent(self, agent_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute("DELETE FROM agents WHERE id = ?;", (agent_id,))
            return cur.rowcount > 0

    def list_permissions(self, agent_id: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM agent_permissions
            WHERE agent_id = ?
            ORDER BY scope_type, resource_id, action;
            """,
            (agent_id,),
        )

    def replace_permissions(
        self,
        agent_id: str,
        items: list[tuple[str, str, str, bool]],
    ) -> list[sqlite3.Row]:
        now = utc_now_iso()
        with self._db.write() as conn:
            conn.execute("DELETE FROM agent_permissions WHERE agent_id = ?;", (agent_id,))
            for scope_type, resource_id, action, allowed in items:
                conn.execute(
                    """
                    INSERT INTO agent_permissions (
                        id, agent_id, scope_type, resource_id, action,
                        allowed, constraints_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '{}', ?);
                    """,
                    (
                        str(uuid.uuid4()),
                        agent_id,
                        scope_type,
                        resource_id,
                        action,
                        1 if allowed else 0,
                        now,
                    ),
                )
        return self.list_permissions(agent_id)

    def list_processes(self, agent_id: str, limit: int = 50) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM agent_processes
            WHERE agent_id = ?
            ORDER BY started_at DESC
            LIMIT ?;
            """,
            (agent_id, limit),
        )

    def get_counts(self) -> tuple[int, int, int]:
        row = self._db.fetch_one(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN lifecycle_state = 'running' THEN 1 ELSE 0 END) AS running,
                SUM(CASE WHEN lifecycle_state IN ('error', 'crashed') THEN 1 ELSE 0 END) AS errored
            FROM agents;
            """
        )
        if not row:
            return (0, 0, 0)
        return (int(row["total"] or 0), int(row["running"] or 0), int(row["errored"] or 0))
