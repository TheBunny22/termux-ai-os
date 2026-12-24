"""SQLite repository for Agent Core memory, profiles, intelligence configs, and run states."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import Database, utc_now_iso


class AgentCoreRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ── Execution Profiles ──────────────────────────────────────────────
    def list_profiles(self) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            "SELECT * FROM agent_execution_profiles ORDER BY is_builtin DESC, name ASC;"
        )

    def get_profile(self, profile_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_execution_profiles WHERE id = ?;", (profile_id,)
        )

    def create_profile(
        self, *, profile_id: str, name: str, description: str, config: dict[str, Any]
    ) -> sqlite3.Row:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_execution_profiles (
                id, name, description, is_builtin, config_json, created_at, updated_at
            ) VALUES (?, ?, ?, 0, ?, ?, ?);
            """,
            (profile_id, name, description, json.dumps(config), now, now),
        )
        row = self.get_profile(profile_id)
        assert row is not None
        return row

    def delete_profile(self, profile_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "DELETE FROM agent_execution_profiles WHERE id = ? AND is_builtin = 0;",
                (profile_id,),
            )
            return cur.rowcount > 0

    # ── Per-Agent Intelligence Config ───────────────────────────────────
    def get_intelligence_config(self, agent_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_intelligence_configs WHERE agent_id = ?;", (agent_id,)
        )

    def upsert_intelligence_config(
        self, *, agent_id: str, profile_id: str | None, config: dict[str, Any]
    ) -> sqlite3.Row:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_intelligence_configs (agent_id, profile_id, config_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                profile_id = excluded.profile_id,
                config_json = excluded.config_json,
                updated_at = excluded.updated_at;
            """,
            (agent_id, profile_id, json.dumps(config), now),
        )
        row = self.get_intelligence_config(agent_id)
        assert row is not None
        return row

    # ── Agent Memories ──────────────────────────────────────────────────
    def prune_expired_memories(self, agent_id: str | None = None) -> int:
        now = utc_now_iso()
        with self._db.write() as conn:
            if agent_id:
                cur = conn.execute(
                    """
                    DELETE FROM agent_memories
                    WHERE agent_id = ? AND expires_at IS NOT NULL AND expires_at <= ?;
                    """,
                    (agent_id, now),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM agent_memories WHERE expires_at IS NOT NULL AND expires_at <= ?;",
                    (now,),
                )
            return cur.rowcount

    def find_memory_by_hash(
        self, *, agent_id: str, memory_type: str, content_hash: str
    ) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT * FROM agent_memories
            WHERE agent_id = ? AND memory_type = ? AND content_hash = ?
            LIMIT 1;
            """,
            (agent_id, memory_type, content_hash),
        )

    def insert_memory(
        self,
        *,
        agent_id: str,
        run_id: str | None,
        user_id: str | None,
        memory_type: str,
        content: str,
        summary: str | None,
        source_ref: str | None,
        metadata: dict[str, Any],
        importance: float,
        content_hash: str,
        expires_at: str | None,
    ) -> sqlite3.Row:
        mid = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_memories (
                id, agent_id, run_id, user_id, memory_type, content, summary,
                source_ref, metadata_json, importance, content_hash, version,
                access_count, expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?);
            """,
            (
                mid,
                agent_id,
                run_id,
                user_id,
                memory_type,
                content,
                summary,
                source_ref,
                json.dumps(metadata),
                importance,
                content_hash,
                expires_at,
                now,
                now,
            ),
        )
        row = self.get_memory(agent_id, mid)
        assert row is not None
        return row

    def get_memory(self, agent_id: str, memory_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_memories WHERE id = ? AND agent_id = ?;",
            (memory_id, agent_id),
        )

    def list_memories(
        self,
        agent_id: str,
        *,
        memory_types: list[str] | None = None,
        limit: int = 100,
    ) -> list[sqlite3.Row]:
        if memory_types:
            placeholders = ",".join("?" for _ in memory_types)
            return self._db.fetch_all(
                f"""
                SELECT * FROM agent_memories
                WHERE agent_id = ? AND memory_type IN ({placeholders})
                ORDER BY importance DESC, updated_at DESC
                LIMIT ?;
                """,
                (agent_id, *memory_types, limit),
            )
        return self._db.fetch_all(
            """
            SELECT * FROM agent_memories
            WHERE agent_id = ?
            ORDER BY importance DESC, updated_at DESC
            LIMIT ?;
            """,
            (agent_id, limit),
        )

    def update_memory(
        self,
        agent_id: str,
        memory_id: str,
        *,
        content: str | None = None,
        summary: str | None = None,
        importance: float | None = None,
        metadata: dict[str, Any] | None = None,
        content_hash: str | None = None,
        bump_version: bool = True,
    ) -> sqlite3.Row | None:
        existing = self.get_memory(agent_id, memory_id)
        if not existing:
            return None
        new_content = content if content is not None else str(existing["content"])
        new_summary = summary if summary is not None else existing["summary"]
        new_imp = importance if importance is not None else float(existing["importance"])
        new_meta = json.dumps(metadata) if metadata is not None else str(existing["metadata_json"])
        new_hash = content_hash if content_hash is not None else str(existing["content_hash"])
        new_ver = int(existing["version"]) + (1 if bump_version else 0)
        self._db.execute(
            """
            UPDATE agent_memories
            SET content = ?, summary = ?, importance = ?, metadata_json = ?,
                content_hash = ?, version = ?, updated_at = ?
            WHERE id = ? AND agent_id = ?;
            """,
            (
                new_content,
                new_summary,
                new_imp,
                new_meta,
                new_hash,
                new_ver,
                utc_now_iso(),
                memory_id,
                agent_id,
            ),
        )
        return self.get_memory(agent_id, memory_id)

    def record_memory_access(self, agent_id: str, memory_ids: list[str]) -> None:
        if not memory_ids:
            return
        placeholders = ",".join("?" for _ in memory_ids)
        with self._db.write() as conn:
            conn.execute(
                f"""
                UPDATE agent_memories
                SET access_count = access_count + 1
                WHERE agent_id = ? AND id IN ({placeholders});
                """,
                (agent_id, *memory_ids),
            )

    # ── Memory Vectors ──────────────────────────────────────────────────
    def memories_without_vector(self, agent_id: str, model: str, limit: int) -> list[sqlite3.Row]:
        """Memories with no vector, or one from another model or an older version of the text."""
        return self._db.fetch_all(
            """
            SELECT m.id, m.content, m.content_hash FROM agent_memories m
            LEFT JOIN agent_memory_vectors v
                ON v.memory_id = m.id AND v.model = ? AND v.content_hash = m.content_hash
            WHERE m.agent_id = ? AND v.memory_id IS NULL
            ORDER BY m.importance DESC, m.updated_at DESC LIMIT ?;
            """,
            (model, agent_id, limit),
        )

    def list_vectors(
        self, agent_id: str, model: str, limit: int | None = None
    ) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT v.memory_id, v.vector FROM agent_memory_vectors v
            JOIN agent_memories m ON m.id = v.memory_id AND m.content_hash = v.content_hash
            WHERE m.agent_id = ? AND v.model = ? LIMIT ?;
            """,
            (agent_id, model, -1 if limit is None else limit),
        )

    def has_vectors(self, agent_id: str, model: str) -> bool:
        return bool(self.list_vectors(agent_id, model, limit=1))

    def save_vectors(self, model: str, vectors: list[tuple[str, str, bytes]]) -> None:
        """Store (memory ID, content hash, vector) rows, skipping memories deleted meanwhile."""
        with self._db.write() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO agent_memory_vectors (memory_id, model, content_hash, vector)
                SELECT id, ?, ?, ? FROM agent_memories WHERE id = ?;
                """,
                [(model, digest, blob, memory_id) for memory_id, digest, blob in vectors],
            )

    def enforce_max_entries(self, agent_id: str, max_entries: int) -> int:
        with self._db.write() as conn:
            cur = conn.execute(
                """
                DELETE FROM agent_memories
                WHERE agent_id = ? AND id NOT IN (
                    SELECT id FROM agent_memories
                    WHERE agent_id = ?
                    ORDER BY importance DESC, updated_at DESC
                    LIMIT ?
                );
                """,
                (agent_id, agent_id, max_entries),
            )
            return cur.rowcount

    def delete_memory(self, agent_id: str, memory_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "DELETE FROM agent_memories WHERE id = ? AND agent_id = ?;",
                (memory_id, agent_id),
            )
            return cur.rowcount > 0

    def clear_memories(self, agent_id: str, *, memory_type: str | None = None) -> int:
        with self._db.write() as conn:
            if memory_type:
                cur = conn.execute(
                    "DELETE FROM agent_memories WHERE agent_id = ? AND memory_type = ?;",
                    (agent_id, memory_type),
                )
            else:
                cur = conn.execute("DELETE FROM agent_memories WHERE agent_id = ?;", (agent_id,))
            return cur.rowcount

    # ── Execution States ────────────────────────────────────────────────
    def upsert_execution_state(
        self,
        *,
        run_id: str,
        agent_id: str,
        current_phase: str,
        current_task: str,
        plan: list[dict[str, Any]],
        completed_steps: list[str],
        pending_steps: list[str],
        memory_refs: list[str],
        saved_memory_refs: list[str],
        context_summary: str | None,
        context_metrics: dict[str, Any],
        iteration_count: int,
        tool_call_count: int,
        retry_count: int,
        no_progress_count: int,
        resumable: bool,
        last_successful_op: str | None,
        completion_reason: str | None,
        error_info: str | None,
    ) -> sqlite3.Row:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO agent_execution_states (
                run_id, agent_id, current_phase, current_task, plan_json,
                completed_steps_json, pending_steps_json, memory_refs_json,
                saved_memory_refs_json, context_summary, context_metrics_json,
                iteration_count, tool_call_count, retry_count, no_progress_count,
                resumable, last_successful_op, completion_reason, error_info,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                current_phase = excluded.current_phase,
                plan_json = excluded.plan_json,
                completed_steps_json = excluded.completed_steps_json,
                pending_steps_json = excluded.pending_steps_json,
                memory_refs_json = excluded.memory_refs_json,
                saved_memory_refs_json = excluded.saved_memory_refs_json,
                context_summary = excluded.context_summary,
                context_metrics_json = excluded.context_metrics_json,
                iteration_count = excluded.iteration_count,
                tool_call_count = excluded.tool_call_count,
                retry_count = excluded.retry_count,
                no_progress_count = excluded.no_progress_count,
                resumable = excluded.resumable,
                last_successful_op = excluded.last_successful_op,
                completion_reason = excluded.completion_reason,
                error_info = excluded.error_info,
                updated_at = excluded.updated_at;
            """,
            (
                run_id,
                agent_id,
                current_phase,
                current_task[:1000],
                json.dumps(plan),
                json.dumps(completed_steps),
                json.dumps(pending_steps),
                json.dumps(memory_refs),
                json.dumps(saved_memory_refs),
                context_summary,
                json.dumps(context_metrics),
                iteration_count,
                tool_call_count,
                retry_count,
                no_progress_count,
                1 if resumable else 0,
                last_successful_op,
                completion_reason,
                error_info,
                now,
                now,
            ),
        )
        row = self.get_execution_state(agent_id, run_id)
        assert row is not None
        return row

    def get_execution_state(self, agent_id: str, run_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM agent_execution_states WHERE run_id = ? AND agent_id = ?;",
            (run_id, agent_id),
        )

    def mark_interrupted_states(self) -> int:
        """Mark active execution states left by an abrupt restart as interrupted/safe-review."""
        with self._db.write() as conn:
            cur = conn.execute(
                """
                UPDATE agent_execution_states
                SET current_phase = 'failed',
                    resumable = CASE WHEN tool_call_count = 0 THEN 1 ELSE 0 END,
                    completion_reason = 'control_plane_restart',
                    error_info = 'Control plane restarted while run was active.',
                    updated_at = ?
                WHERE current_phase NOT IN ('completed', 'failed', 'cancelled', 'timed_out');
                """,
                (utc_now_iso(),),
            )
            return cur.rowcount
