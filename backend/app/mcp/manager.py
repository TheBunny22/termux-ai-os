"""MCP server connection lifecycle, encrypted auth tokens, and tool synchronization."""

from __future__ import annotations

import json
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
from app.security.vault import SecretVault
from app.tools.base import ToolDefinition, ToolExecutionContext
from app.tools.registry import ToolRegistry


class McpManager:
    """Manages MCP server connections, credential encryption, and ToolRegistry sync."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        ext_repo: ExtensionRepository,
        tool_registry: ToolRegistry,
        vault: SecretVault,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db
        self._ext = ext_repo
        self._registry = tool_registry
        self._vault = vault
        self._http_transport = http_transport
        self._secret_cache: dict[str, tuple[bytes, bytes]] = {}

    def set_http_transport(self, transport: httpx.AsyncBaseTransport | None) -> None:
        self._http_transport = transport

    def store_server_token(self, server_id: str, plaintext_token: str) -> str:
        ciphertext, nonce, _ver, hint = self._vault.encrypt(
            plaintext_token,
            associated_id=f"mcp:{server_id}",
        )
        self._secret_cache[server_id] = (ciphertext, nonce)
        return hint

    def clear_server_token(self, server_id: str) -> None:
        self._secret_cache.pop(server_id, None)

    def _get_auth_token(self, server_id: str) -> str | None:
        pair = self._secret_cache.get(server_id)
        if not pair:
            return None
        return self._vault.decrypt(pair[0], pair[1], associated_id=f"mcp:{server_id}")

    def _make_client(self, row: sqlite3.Row) -> HttpMcpClient | StdioMcpClient:
        server_id = str(row["id"])
        transport = McpTransport(str(row["transport"]))
        timeout_sec = float(int(row["timeout_sec"]))
        if transport == McpTransport.HTTP:
            return HttpMcpClient(
                str(row["endpoint"]),
                timeout_sec=timeout_sec,
                auth_token=self._get_auth_token(server_id),
                allow_private=self._settings.allow_private_urls,
                transport=self._http_transport,
            )
        args = [str(a) for a in json.loads(str(row["args_json"]))]
        mcp_root = self._settings.resolved_data_dir / "mcp"
        mcp_root.mkdir(parents=True, exist_ok=True)
        sandbox_dir = resolve_within_root(mcp_root, server_id)
        return StdioMcpClient(
            str(row["endpoint"]),
            args,
            timeout_sec=timeout_sec,
            working_dir=sandbox_dir,
        )

    async def connect_and_sync(self, server_id: str) -> list[str]:
        row = self._ext.get_mcp_server(server_id)
        if not row:
            raise not_found("MCP server not found.")

        client = self._make_client(row)
        token = self._get_auth_token(server_id)
        extra = (token,) if token else ()
        try:
            tools = await client.list_tools()
        except Exception as exc:
            safe_err = redact_text(str(exc), extra_secrets=extra)[:300]
            self._db.execute(
                """
                UPDATE mcp_servers SET status = ?, last_error = ?, updated_at = ?
                WHERE id = ?;
                """,
                (McpStatus.ERROR.value, safe_err, utc_now_iso(), server_id),
            )
            raise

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
