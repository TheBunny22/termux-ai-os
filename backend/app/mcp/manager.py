"""MCP server connection lifecycle, encrypted auth tokens, and tool synchronization."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
from typing import Any

import httpx

from app.config import Settings
from app.db.connection import Database, utc_now_iso
from app.db.repositories.extensions import ExtensionRepository
from app.domain.enums import McpStatus, McpTransport, ToolRiskLevel, ToolSourceType
from app.domain.errors import not_found
from app.mcp.client import HttpMcpClient, StdioMcpClient
from app.security.path_guard import resolve_within_root
from app.security.redaction import redact_text
from app.security.secret_store import SecretStore
from app.tools.base import ToolDefinition, ToolExecutionContext
from app.tools.registry import ToolRegistry

logger = logging.getLogger("app.mcp")

#: Waits between reconnect attempts after a restart, while the network may still be coming up.
_RECONNECT_DELAYS_SEC = (0.0, 10.0, 30.0, 120.0, 600.0)


class McpManager:
    """Manages MCP server connections, their secrets, and ToolRegistry sync."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        ext_repo: ExtensionRepository,
        tool_registry: ToolRegistry,
        secrets: SecretStore,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db
        self._ext = ext_repo
        self._registry = tool_registry
        self._secrets = secrets
        self._http_transport = http_transport

    def set_http_transport(self, transport: httpx.AsyncBaseTransport | None) -> None:
        self._http_transport = transport

    def store_secret(self, server_id: str, value: str, env_key: str | None = None) -> str:
        return self._secrets.put(self._secret_id(server_id, env_key), value)

    def clear_secrets(self, server_id: str) -> None:
        self._secrets.delete(self._secret_id(server_id))

    def secret_hints(self, server_id: str) -> dict[str, str]:
        base = self._secret_id(server_id)
        return {
            secret_id.removeprefix(base).removeprefix(":") or "token": hint
            for secret_id, hint in self._secrets.hints(base).items()
        }

    @staticmethod
    def _secret_id(server_id: str, env_key: str | None = None) -> str:
        return f"mcp:{server_id}:{env_key}" if env_key else f"mcp:{server_id}"

    def _make_client(self, row: sqlite3.Row) -> HttpMcpClient | StdioMcpClient:
        server_id = str(row["id"])
        transport = McpTransport(str(row["transport"]))
        timeout_sec = float(int(row["timeout_sec"]))
        if transport == McpTransport.HTTP:
            return HttpMcpClient(
                str(row["endpoint"]),
                timeout_sec=timeout_sec,
                auth_token=self._secrets.get(self._secret_id(server_id)),
                allow_private=self._settings.allow_private_urls,
                transport=self._http_transport,
            )
        args = [str(a) for a in json.loads(str(row["args_json"]))]
        mcp_root = self._settings.resolved_data_dir / "mcp"
        mcp_root.mkdir(parents=True, exist_ok=True)
        sandbox_dir = resolve_within_root(mcp_root, server_id)
        # A saved value wins over one from the environment the app was started with.
        env = {
            key: value
            for key in (str(k) for k in json.loads(str(row["env_keys_json"])))
            if (value := self._secrets.get(self._secret_id(server_id, key)) or os.environ.get(key))
        }
        return StdioMcpClient(
            str(row["endpoint"]),
            args,
            timeout_sec=timeout_sec,
            working_dir=sandbox_dir,
            env=env,
        )

    async def reconnect_enabled(self) -> None:
        """Bring back the servers that were connected before the app stopped."""
        waiting = [str(row["id"]) for row in self._ext.list_mcp_servers() if row["enabled"]]
        for server_id in waiting:
            self._db.execute(
                "UPDATE mcp_servers SET status = ? WHERE id = ?;",
                (McpStatus.CONNECTING.value, server_id),
            )
        for delay in _RECONNECT_DELAYS_SEC:
            if not waiting:
                return
            await asyncio.sleep(delay)
            done = await asyncio.gather(*(self._reconnect(server_id) for server_id in waiting))
            waiting = [server_id for server_id, ok in zip(waiting, done, strict=True) if not ok]

    async def _reconnect(self, server_id: str) -> bool:
        """Return whether there is nothing left to do for this server."""
        row = self._ext.get_mcp_server(server_id)
        if not row or not row["enabled"] or str(row["status"]) == McpStatus.CONNECTED.value:
            return True
        try:
            await self.connect_and_sync(server_id, only_if_enabled=True)
        except Exception as exc:
            logger.warning("MCP server could not be reconnected: %s.", type(exc).__name__)
            return False
        return True

    async def connect_and_sync(self, server_id: str, *, only_if_enabled: bool = False) -> list[str]:
        row = self._ext.get_mcp_server(server_id)
        if not row:
            raise not_found("MCP server not found.")

        try:
            tools = await self._make_client(row).list_tools()
        except Exception as exc:
            safe_err = redact_text(str(exc))[:300]
            self._db.execute(
                """
                UPDATE mcp_servers SET status = ?, last_error = ?, updated_at = ?
                WHERE id = ?;
                """,
                (McpStatus.ERROR.value, safe_err, utc_now_iso(), server_id),
            )
            raise

        # The server may have been removed or switched off while it was answering.
        latest = self._ext.get_mcp_server(server_id)
        if not latest:
            raise not_found("MCP server not found.")
        if only_if_enabled and not latest["enabled"]:
            return []
        now = utc_now_iso()
        self._db.execute(
            """
            UPDATE mcp_servers
            SET enabled = 1, status = ?, last_error = NULL, last_synced_at = ?, updated_at = ?
            WHERE id = ?;
            """,
            (McpStatus.CONNECTED.value, now, now, server_id),
        )

        self._registry.unregister_by_source(ToolSourceType.MCP.value, server_id)
        server_slug = str(row["name"]).lower().replace(" ", "_")
        synced_names: list[str] = []

        for meta in tools:
            raw_name = str(meta["name"])
            canonical = raw_name if raw_name.startswith("mcp.") else f"mcp.{server_slug}.{raw_name}"
            canonical = canonical[:128]
            schema = meta.get("inputSchema")
            if not isinstance(schema, dict):
                schema = {"type": "object"}

            def _make_handler(srv_id: str, remote_name: str) -> Any:
                async def _invoke(args: dict[str, Any], _ctx: ToolExecutionContext) -> Any:
                    latest = self._ext.get_mcp_server(srv_id)
                    if not latest:
                        raise not_found("MCP server no longer exists.")
                    active_client = self._make_client(latest)
                    return await active_client.call_tool(remote_name, args)

                return _invoke

            definition = ToolDefinition(
                source_type=ToolSourceType.MCP,
                source_id=server_id,
                name=canonical,
                description=str(meta.get("description") or f"MCP tool {raw_name}"),
                input_schema=schema,
                permission_scope=f"mcp:{server_id}",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=int(row["timeout_sec"]),
            )
            self._registry.register(definition, _make_handler(server_id, raw_name))
            synced_names.append(canonical)

        return synced_names

    def disconnect(self, server_id: str) -> None:
        if not self._ext.get_mcp_server(server_id):
            raise not_found("MCP server not found.")
        self._registry.unregister_by_source(ToolSourceType.MCP.value, server_id)
        self._db.execute(
            """
            UPDATE mcp_servers SET enabled = 0, status = ?, updated_at = ?
            WHERE id = ?;
            """,
            (McpStatus.DISCONNECTED.value, utc_now_iso(), server_id),
        )
