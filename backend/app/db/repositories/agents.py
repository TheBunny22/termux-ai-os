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
        # The system agent has its own page and is never part of the ordinary list.
        clauses = ["is_system = 0"]
        params: list[Any] = []
        if state:
            clauses.append("lifecycle_state = ?")
            params.append(state)
        if provider_id:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        if query:
            # Escape SQL LIKE wildcards (% and _) so a literal search for
            # e.g. "100%" does not match every row.
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            clauses.append(
                "(LOWER(name) LIKE ? ESCAPE '\\' "
                "OR LOWER(slug) LIKE ? ESCAPE '\\' "
                "OR LOWER(model) LIKE ? ESCAPE '\\')"
            )
            params.extend([like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}"
        params.extend([limit, offset])
        return self._db.fetch_all(
            f"SELECT * FROM agents {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?;",
            tuple(params),
        )

    def get_agent(self, agent_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM agents WHERE id = ?;", (agent_id,))

    def get_system_agent(self) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM agents WHERE is_system = 1;")

    def is_system_channel(self, channel: str) -> bool:
        """Whether a live channel (``agent:<id>`` or ``run:<id>``) belongs to the system agent."""
        kind, _, item_id = channel.partition(":")
        sql = (
            "SELECT is_system FROM agents WHERE id = ?;"
            if kind == "agent"
            else "SELECT a.is_system FROM agent_runs r JOIN agents a ON a.id = r.agent_id "
            "WHERE r.id = ?;"
        )
        row = self._db.fetch_one(sql, (item_id,))
        return row is not None and bool(row["is_system"])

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
        is_system: bool = False,
    ) -> sqlite3.Row:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agents (
                id, slug, name, description, provider_id, model, system_prompt,
                lifecycle_state, desired_state, restart_policy, max_restarts,
                heartbeat_interval_sec, max_concurrent_runs, workspace_dir,
                parameters_json, last_error, created_at, updated_at, is_system
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'created', 'stopped', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?);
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
                int(is_system),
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
        *,
        last_error: str | None = None,
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE agents
            SET lifecycle_state = ?, desired_state = ?, last_error = ?, updated_at = ?
            WHERE id = ?;
            """,
            (lifecycle_state, desired_state, last_error, utc_now_iso(), agent_id),
        )
        return self.get_agent(agent_id)

    def set_system_prompt(self, agent_id: str, system_prompt: str) -> None:
        self._db.execute(
            "UPDATE agents SET system_prompt = ? WHERE id = ?;", (system_prompt, agent_id)
        )

    def set_model(self, agent_id: str, provider_id: str, model: str) -> None:
        self._db.execute(
            "UPDATE agents SET provider_id = ?, model = ?, updated_at = ? WHERE id = ?;",
            (provider_id, model, utc_now_iso(), agent_id),
        )

    def list_started(self) -> list[sqlite3.Row]:
        """Agents the user has started and not stopped since. The system agent has no process."""
        return self._db.fetch_all(
            "SELECT * FROM agents WHERE desired_state = 'running' AND is_system = 0 "
            "ORDER BY created_at;"
        )

    def clear_step_limit(self, agent_id: str) -> None:
        """Drop the API-only step limit once the loop settings are saved explicitly."""
        self._db.execute(
            "UPDATE agents SET parameters_json = json_remove(parameters_json, '$.max_tool_steps') "
            "WHERE id = ?;",
            (agent_id,),
        )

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

    def list_agents_with_tool(self, tool_name: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT a.* FROM agents a JOIN agent_permissions p ON p.agent_id = a.id
            WHERE p.scope_type = 'tool' AND p.resource_id = ? AND p.action = 'invoke'
              AND p.allowed = 1
            ORDER BY a.slug;
            """,
            (tool_name,),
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

    def create_process(
        self,
        *,
        process_id: str,
        agent_id: str,
        restart_attempt: int,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO agent_processes (
                id, agent_id, pid, status, started_at, restart_attempt
            ) VALUES (?, ?, NULL, 'starting', ?, ?);
            """,
            (process_id, agent_id, utc_now_iso(), restart_attempt),
        )

    def update_process_started(self, process_id: str, *, pid: int | None, status: str) -> None:
        self._db.execute(
            "UPDATE agent_processes SET pid = ?, status = ? WHERE id = ?;",
            (pid, status, process_id),
        )

    def update_process_ready(
        self,
        process_id: str,
        *,
        ready_at: str,
        rss_bytes: int | None,
    ) -> None:
        self._db.execute(
            """
            UPDATE agent_processes
            SET status = 'running', ready_at = ?, last_heartbeat_at = ?, rss_bytes = ?
            WHERE id = ?;
            """,
            (ready_at, ready_at, rss_bytes, process_id),
        )

    def update_process_heartbeat(
        self,
        process_id: str,
        *,
        last_heartbeat_at: str,
        rss_bytes: int | None,
        cpu_percent: float | None,
    ) -> None:
        self._db.execute(
            """
            UPDATE agent_processes
            SET last_heartbeat_at = ?, rss_bytes = ?, cpu_percent = ?
            WHERE id = ?;
            """,
            (last_heartbeat_at, rss_bytes, cpu_percent, process_id),
        )

    def finish_process(
        self,
        process_id: str,
        *,
        status: str,
        exited_at: str,
        exit_code: int | None,
        stop_reason: str,
    ) -> None:
        self._db.execute(
            """
            UPDATE agent_processes
            SET status = ?, exited_at = ?, exit_code = ?, stop_reason = ?
            WHERE id = ?;
            """,
            (status, exited_at, exit_code, stop_reason, process_id),
        )

    def get_active_process(self, agent_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT * FROM agent_processes
            WHERE agent_id = ? AND status IN ('starting', 'running', 'stopping')
            ORDER BY started_at DESC
            LIMIT 1;
            """,
            (agent_id,),
        )

    def list_active_processes(self) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM agent_processes
            WHERE status IN ('starting', 'running', 'stopping');
            """
        )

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
            FROM agents WHERE is_system = 0;
            """
        )
        if not row:
            return (0, 0, 0)
        return (int(row["total"] or 0), int(row["running"] or 0), int(row["errored"] or 0))
