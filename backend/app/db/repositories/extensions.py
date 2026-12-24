"""SQLite repository for plugins, MCP servers, and registered tools."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import Database, utc_now_iso


class ExtensionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    # --- Plugins ---
    def list_plugins(self) -> list[sqlite3.Row]:
        return self._db.fetch_all("SELECT * FROM plugins ORDER BY name ASC;")

    def get_plugin(self, plugin_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM plugins WHERE id = ?;", (plugin_id,))

    def get_plugin_by_name(self, name: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM plugins WHERE name = ?;", (name,))

    def upsert_discovered_plugin(
        self,
        *,
        name: str,
        version: str,
        description: str,
        entrypoint: str,
        manifest: dict[str, Any],
        integrity_hash: str,
        requested_permissions: list[str],
    ) -> tuple[sqlite3.Row, bool]:
        now = utc_now_iso()
        existing = self._db.fetch_one(
            "SELECT id, integrity_hash, enabled FROM plugins WHERE name = ?;",
            (name,),
        )
        hash_changed = False
        if existing:
            plugin_id = str(existing["id"])
            if str(existing["integrity_hash"]) != integrity_hash:
                hash_changed = True
                # Never silently preserve trust when plugin files change.
                self._db.execute(
                    """
                    UPDATE plugins
                    SET version = ?, description = ?, entrypoint = ?, manifest_json = ?,
                        integrity_hash = ?, requested_permissions_json = ?,
                        enabled = 0, status = 'discovered', last_error = NULL, updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        version,
                        description,
                        entrypoint,
                        json.dumps(manifest),
                        integrity_hash,
                        json.dumps(requested_permissions),
                        now,
                        plugin_id,
                    ),
                )
            else:
                self._db.execute(
                    """
                    UPDATE plugins
                    SET version = ?, description = ?, entrypoint = ?, manifest_json = ?,
                        requested_permissions_json = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        version,
                        description,
                        entrypoint,
                        json.dumps(manifest),
                        json.dumps(requested_permissions),
                        now,
                        plugin_id,
                    ),
                )
        else:
            plugin_id = str(uuid.uuid4())
            self._db.execute(
                """
                INSERT INTO plugins (
                    id, name, version, description, entrypoint, manifest_json,
                    integrity_hash, requested_permissions_json, status, enabled,
                    last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'discovered', 0, NULL, ?, ?);
                """,
                (
                    plugin_id,
                    name,
                    version,
                    description,
                    entrypoint,
                    json.dumps(manifest),
                    integrity_hash,
                    json.dumps(requested_permissions),
                    now,
                    now,
                ),
            )
        row = self.get_plugin(plugin_id)
        assert row is not None
        return row, hash_changed

    def set_plugin_state(
        self,
        plugin_id: str,
        enabled: bool,
        status: str,
        *,
        last_error: str | None = None,
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE plugins
            SET enabled = ?, status = ?, last_error = ?, updated_at = ?
            WHERE id = ?;
            """,
            (1 if enabled else 0, status, last_error, utc_now_iso(), plugin_id),
        )
        return self.get_plugin(plugin_id)

    def delete_plugin(self, plugin_id: str) -> bool:
        with self._db.write() as conn:
            conn.execute(
                "DELETE FROM registered_tools WHERE source_type = 'plugin' AND source_id = ?;",
                (plugin_id,),
            )
            cur = conn.execute("DELETE FROM plugins WHERE id = ?;", (plugin_id,))
            return cur.rowcount > 0

    def count_plugins(self) -> tuple[int, int]:
        row = self._db.fetch_one(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS enabled
            FROM plugins;
            """
        )
        return (int(row["total"] or 0), int(row["enabled"] or 0)) if row else (0, 0)

    # --- MCP Servers ---
    def list_mcp_servers(self) -> list[sqlite3.Row]:
        return self._db.fetch_all("SELECT * FROM mcp_servers ORDER BY name ASC;")

    def get_mcp_server(self, server_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM mcp_servers WHERE id = ?;", (server_id,))

    def get_mcp_by_name(self, name: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT id FROM mcp_servers WHERE name = ?;", (name,))

    def create_mcp_server(
        self,
        *,
        name: str,
        transport: str,
        endpoint: str,
        args: list[str],
        env_keys: list[str],
        timeout_sec: int,
    ) -> sqlite3.Row:
        server_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO mcp_servers (
                id, name, transport, endpoint, args_json, env_keys_json,
                working_dir, timeout_sec, enabled, status, last_error,
                last_synced_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 0, 'disconnected', NULL, NULL, ?, ?);
            """,
            (
                server_id,
                name,
                transport,
                endpoint,
                json.dumps(args),
                json.dumps(env_keys),
                timeout_sec,
                now,
                now,
            ),
        )
        row = self.get_mcp_server(server_id)
        assert row is not None
        return row

    def update_mcp_server(
        self,
        server_id: str,
        *,
        name: str,
        endpoint: str,
        args: list[str],
        env_keys: list[str],
        timeout_sec: int,
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE mcp_servers
            SET name = ?, endpoint = ?, args_json = ?, env_keys_json = ?,
                timeout_sec = ?, updated_at = ?
            WHERE id = ?;
            """,
            (
                name,
                endpoint,
                json.dumps(args),
                json.dumps(env_keys),
                timeout_sec,
                utc_now_iso(),
                server_id,
            ),
        )
        return self.get_mcp_server(server_id)

    def delete_mcp_server(self, server_id: str) -> bool:
        with self._db.write() as conn:
            conn.execute(
                "DELETE FROM registered_tools WHERE source_type = 'mcp' AND source_id = ?;",
                (server_id,),
            )
            cur = conn.execute("DELETE FROM mcp_servers WHERE id = ?;", (server_id,))
            return cur.rowcount > 0

    def count_mcp_servers(self) -> tuple[int, int]:
        row = self._db.fetch_one(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'connected' THEN 1 ELSE 0 END) AS connected
            FROM mcp_servers;
            """
        )
        return (int(row["total"] or 0), int(row["connected"] or 0)) if row else (0, 0)

    # --- Registered Tools ---
    def list_tools(
        self,
        *,
        source_type: str | None = None,
        source_id: str | None = None,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if source_type:
            clauses.append("source_type = ?")
            params.append(source_type)
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._db.fetch_all(
            f"SELECT * FROM registered_tools {where_sql} ORDER BY name ASC;",
            tuple(params),
        )

    def get_tool(self, tool_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM registered_tools WHERE id = ?;", (tool_id,))

    def update_tool(
        self,
        tool_id: str,
        *,
        enabled: bool,
        timeout_sec: int,
        max_output_bytes: int,
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE registered_tools
            SET enabled = ?, timeout_sec = ?, max_output_bytes = ?, updated_at = ?
            WHERE id = ?;
            """,
            (1 if enabled else 0, timeout_sec, max_output_bytes, utc_now_iso(), tool_id),
        )
        return self.get_tool(tool_id)

    def count_tools(self) -> int:
        row = self._db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM registered_tools "
            "WHERE permission_scope NOT LIKE 'system:%';"
        )
        return int(row["cnt"]) if row else 0
