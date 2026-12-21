"""Unified in-memory tool handler registry synced with SQLite registered_tools."""

from __future__ import annotations

import json
import uuid

from app.db.connection import Database, utc_now_iso
from app.domain.errors import conflict
from app.tools.base import ToolDefinition, ToolHandler


class ToolRegistry:
    """Tracks executable handlers for builtin, plugin, and MCP tools."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._handlers: dict[str, ToolHandler] = {}

    def register(self, definition: ToolDefinition, handler: ToolHandler) -> None:
        now = utc_now_iso()
        existing = self._db.fetch_one(
            "SELECT id, source_type, source_id FROM registered_tools WHERE name = ?;",
            (definition.name,),
        )
        if existing:
            existing_owner = (
                str(existing["source_type"]),
                str(existing["source_id"]) if existing["source_id"] else None,
            )
            new_owner = (definition.source_type.value, definition.source_id)
            if existing_owner != new_owner:
                raise conflict(
                    f"Tool name '{definition.name}' is already registered by "
                    f"another source ({existing_owner[0]})."
                )
            self._handlers[definition.name] = handler
            self._db.execute(
                """
                UPDATE registered_tools
                SET source_type = ?, source_id = ?, description = ?,
                    input_schema_json = ?, permission_scope = ?, risk_level = ?,
                    timeout_sec = ?, max_output_bytes = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    definition.source_type.value,
                    definition.source_id,
                    definition.description,
                    json.dumps(definition.input_schema),
                    definition.permission_scope,
                    definition.risk_level.value,
                    definition.timeout_sec,
                    definition.max_output_bytes,
                    now,
                    str(existing["id"]),
                ),
            )
        else:
            self._handlers[definition.name] = handler
            self._db.execute(
                """
                INSERT INTO registered_tools (
                    id, source_type, source_id, name, description, input_schema_json,
                    permission_scope, risk_level, enabled, timeout_sec,
                    max_output_bytes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?);
                """,
                (
                    str(uuid.uuid4()),
                    definition.source_type.value,
                    definition.source_id,
                    definition.name,
                    definition.description,
                    json.dumps(definition.input_schema),
                    definition.permission_scope,
                    definition.risk_level.value,
                    definition.timeout_sec,
                    definition.max_output_bytes,
                    now,
                ),
            )

    def unregister_by_source(self, source_type: str, source_id: str) -> None:
        rows = self._db.fetch_all(
            "SELECT name FROM registered_tools WHERE source_type = ? AND source_id = ?;",
            (source_type, source_id),
        )
        for row in rows:
            self._handlers.pop(str(row["name"]), None)

    def get_handler(self, tool_name: str) -> ToolHandler | None:
        return self._handlers.get(tool_name)
