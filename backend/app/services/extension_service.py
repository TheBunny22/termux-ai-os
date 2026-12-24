"""Plugin registry, MCP server registry, and unified tool catalog service."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import (
    LogLevel,
    McpStatus,
    McpTransport,
    PluginStatus,
    ToolRiskLevel,
    ToolSourceType,
    UserRole,
)
from app.domain.errors import AppError, conflict, not_found, policy_denied, validation_error
from app.mcp.manager import McpManager
from app.plugins.loader import inspect_plugin_dir, load_approved_plugin
from app.schemas.extensions import (
    McpSecretStatusResponse,
    McpServerCreateRequest,
    McpServerResponse,
    McpServerUpdateRequest,
    McpSyncResponse,
    PluginResponse,
    RegisteredToolResponse,
    ToolInvocationResponse,
    ToolInvokeRequest,
    ToolUpdateRequest,
)
from app.schemas.system import LogEntryResponse
from app.security.path_guard import resolve_within_root
from app.security.rbac import require_role
from app.security.redaction import redact_text
from app.security.url_guard import validate_outbound_url
from app.services.agent_access import SYSTEM_TOOL_NAMES, can_use_system_agent
from app.services.principal import Principal
from app.tools.constants import ALLOWED_STDIO_COMMANDS, SHELL_META
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry


def _plugin_from_row(row: sqlite3.Row) -> PluginResponse:
    return PluginResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        version=str(row["version"]),
        description=str(row["description"]),
        entrypoint=str(row["entrypoint"]),
        integrity_hash=str(row["integrity_hash"]),
        requested_permissions=list(json.loads(str(row["requested_permissions_json"]))),
        status=PluginStatus(str(row["status"])),
        enabled=bool(row["enabled"]),
        last_error=str(row["last_error"]) if row["last_error"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _mcp_from_row(row: sqlite3.Row, secrets: dict[str, str]) -> McpServerResponse:
    return McpServerResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        transport=McpTransport(str(row["transport"])),
        endpoint=str(row["endpoint"]),
        args=list(json.loads(str(row["args_json"]))),
        env_keys=list(json.loads(str(row["env_keys_json"]))),
        secrets=secrets,
        working_dir=str(row["working_dir"]) if row["working_dir"] else None,
        timeout_sec=int(row["timeout_sec"]),
        enabled=bool(row["enabled"]),
        status=McpStatus(str(row["status"])),
        last_error=str(row["last_error"]) if row["last_error"] else None,
        last_synced_at=str(row["last_synced_at"]) if row["last_synced_at"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _tool_from_row(row: sqlite3.Row, available: bool) -> RegisteredToolResponse:
    return RegisteredToolResponse(
        id=str(row["id"]),
        source_type=ToolSourceType(str(row["source_type"])),
        source_id=str(row["source_id"]) if row["source_id"] else None,
        name=str(row["name"]),
        description=str(row["description"]),
        input_schema=dict(json.loads(str(row["input_schema_json"]))),
        permission_scope=str(row["permission_scope"]),
        risk_level=ToolRiskLevel(str(row["risk_level"])),
        enabled=bool(row["enabled"]),
        available=available,
        timeout_sec=int(row["timeout_sec"]),
        max_output_bytes=int(row["max_output_bytes"]),
        updated_at=str(row["updated_at"]),
    )


def _log_entry_from_row(row: sqlite3.Row) -> LogEntryResponse:
    return LogEntryResponse(
        id=int(row["id"]),
        level=LogLevel(str(row["level"])),
        category=str(row["category"]),
        agent_id=str(row["agent_id"]) if row["agent_id"] else None,
        run_id=str(row["run_id"]) if row["run_id"] else None,
        source=str(row["source"]),
        message=str(row["message"]),
        payload=dict(json.loads(str(row["payload_json"]))),
        created_at=str(row["created_at"]),
    )


class ExtensionService:
    def __init__(
        self,
        settings: Settings,
        repo: ExtensionRepository,
        system_repo: SystemRepository,
        tool_registry: ToolRegistry,
        tool_executor: ToolExecutor,
        mcp_manager: McpManager,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._system = system_repo
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._mcp_manager = mcp_manager

    def _mcp(self, row: sqlite3.Row) -> McpServerResponse:
        return _mcp_from_row(row, self._mcp_manager.secret_hints(str(row["id"])))

    def _tool(self, row: sqlite3.Row) -> RegisteredToolResponse:
        return _tool_from_row(row, self._tool_registry.get_handler(str(row["name"])) is not None)

    def _validate_mcp_target(self, transport: McpTransport, endpoint: str, args: list[str]) -> str:
        cleaned = endpoint.strip()
        if transport == McpTransport.STDIO:
            if cleaned not in ALLOWED_STDIO_COMMANDS:
                raise policy_denied(
                    f"stdio executable '{cleaned}' is not in the allowlist "
                    f"({', '.join(sorted(ALLOWED_STDIO_COMMANDS))})."
                )
            for arg in args:
                if any(ch in arg for ch in SHELL_META):
                    raise policy_denied("Shell metacharacters are forbidden in MCP argv entries.")
            return cleaned
        return validate_outbound_url(
            cleaned,
            allow_loopback_http=False,
            allow_private=self._settings.allow_private_urls,
            resolve_dns=True,
        )

    def _register_plugin_dir(self, plugin_dir: Path) -> PluginResponse:
        plugins_root = self._settings.plugins_dir.resolve()
        manifest, entry_path, digest = inspect_plugin_dir(plugin_dir)
        entrypoint_rel = str(entry_path.relative_to(plugins_root)).replace("\\", "/")
        row, hash_changed = self._repo.upsert_discovered_plugin(
            name=manifest.name,
            version=manifest.version,
            description=manifest.description,
            entrypoint=entrypoint_rel,
            manifest=manifest.model_dump(mode="json"),
            integrity_hash=digest,
            requested_permissions=manifest.permissions,
        )
        if hash_changed:
            self._tool_registry.unregister_by_source(ToolSourceType.PLUGIN.value, str(row["id"]))
        return _plugin_from_row(row)

    # --- Plugins ---
    def list_plugins(self, principal: Principal) -> list[PluginResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [_plugin_from_row(r) for r in self._repo.list_plugins()]

    def get_plugin(self, principal: Principal, plugin_id: str) -> PluginResponse:
        require_role(principal.role, UserRole.VIEWER)
        row = self._repo.get_plugin(plugin_id)
        if not row:
            raise not_found("Plugin not found.")
        return _plugin_from_row(row)

    def register_plugin(self, principal: Principal, directory: str) -> PluginResponse:
        """Register a single plugin folder under plugins_dir (starts disabled/untrusted)."""
        require_role(principal.role, UserRole.ADMIN)
        plugins_dir = self._settings.plugins_dir
        plugins_dir.mkdir(parents=True, exist_ok=True)
        target_dir = resolve_within_root(plugins_dir, directory.strip())
        if target_dir is None or not target_dir.is_dir():
            raise policy_denied("Plugin directory escapes plugins root or does not exist.")
        plugin = self._register_plugin_dir(target_dir)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="plugin.registered",
            target_type="plugin",
            target_id=plugin.id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"name": plugin.name, "version": plugin.version},
        )
        return plugin

    def discover_plugins(self, principal: Principal) -> list[PluginResponse]:
        require_role(principal.role, UserRole.ADMIN)
        plugins_dir = self._settings.plugins_dir
        plugins_dir.mkdir(parents=True, exist_ok=True)
        for entry in sorted(plugins_dir.iterdir()):
            manifest_path = entry / "manifest.json"
            if not entry.is_dir() or not manifest_path.is_file():
                continue
            try:
                self._register_plugin_dir(entry)
            except (AppError, ValueError, OSError) as exc:
                self._system.append_log(
                    level="warning",
                    category="plugin",
                    source="plugin.discover",
                    message=f"Skipped invalid plugin '{entry.name}': {redact_text(str(exc))[:240]}",
                )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="plugin.discovered",
            target_type="plugin",
            target_id=None,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self.list_plugins(principal)

    def load_enabled_plugins(self) -> None:
        """Load the plugins that were enabled before the app stopped."""
        for row in self._repo.list_plugins():
            if row["enabled"]:
                # A failed plugin shows its error on its own row and does not stop the others.
                with contextlib.suppress(AppError):
                    self._load_plugin_row(None, row, "plugin.restored")

    def _load_plugin_row(
        self, principal: Principal | None, row: sqlite3.Row, action: str
    ) -> PluginResponse:
        plugin_id = str(row["id"])
        actor: dict[str, Any] = {
            "actor_type": principal.audit_actor_type if principal else "system",
            "actor_id": principal.user_id if principal else None,
            "request_id": principal.request_id if principal else None,
            "ip_address": principal.ip_address if principal else None,
        }
        # Off until it has loaded: a plugin that takes the app down is not tried at every start.
        self._repo.set_plugin_state(
            plugin_id, False, PluginStatus.ERROR.value, last_error="Loading did not finish."
        )
        try:
            tool_count = load_approved_plugin(
                plugin_id=plugin_id,
                plugins_root=self._settings.plugins_dir,
                entrypoint_rel=str(row["entrypoint"]),
                expected_hash=str(row["integrity_hash"]),
                tool_registry=self._tool_registry,
            )
        except (Exception, SystemExit) as exc:
            self._tool_registry.unregister_by_source(ToolSourceType.PLUGIN.value, plugin_id)
            err_msg = redact_text(exc.message if isinstance(exc, AppError) else str(exc))[:300]
            self._repo.set_plugin_state(
                plugin_id,
                False,
                PluginStatus.ERROR.value,
                last_error=err_msg,
            )
            self._system.append_audit(
                action="plugin.load_failed",
                target_type="plugin",
                target_id=plugin_id,
                outcome="denied"
                if isinstance(exc, AppError) and exc.code == "POLICY_DENIED"
                else "failure",
                metadata={"reason": err_msg},
                **actor,
            )
            if isinstance(exc, AppError):
                raise
            raise AppError("PLUGIN_LOAD_ERROR", f"Plugin failed to load: {err_msg}", 500) from None

        updated = self._repo.set_plugin_state(
            plugin_id,
            True,
            PluginStatus.LOADED.value,
            last_error=None,
        )
        assert updated is not None
        self._system.append_audit(
            action=action,
            target_type="plugin",
            target_id=plugin_id,
            outcome="success",
            metadata={"tools_loaded": tool_count},
            **actor,
        )
        return _plugin_from_row(updated)

    def set_plugin_enabled(
        self,
        principal: Principal,
        plugin_id: str,
        enabled: bool,
    ) -> PluginResponse:
        require_role(principal.role, UserRole.ADMIN)
        row = self._repo.get_plugin(plugin_id)
        if not row:
            raise not_found("Plugin not found.")

        if enabled:
            return self._load_plugin_row(principal, row, "plugin.enabled")

        self._tool_registry.unregister_by_source(ToolSourceType.PLUGIN.value, plugin_id)
        updated = self._repo.set_plugin_state(
            plugin_id,
            False,
            PluginStatus.DISABLED.value,
            last_error=None,
        )
        assert updated is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="plugin.disabled",
            target_type="plugin",
            target_id=plugin_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return _plugin_from_row(updated)

    def reload_plugin(self, principal: Principal, plugin_id: str) -> PluginResponse:
        require_role(principal.role, UserRole.ADMIN)
        row = self._repo.get_plugin(plugin_id)
        if not row:
            raise not_found("Plugin not found.")
        return self._load_plugin_row(principal, row, "plugin.reloaded")

    def delete_plugin(self, principal: Principal, plugin_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        self._tool_registry.unregister_by_source(ToolSourceType.PLUGIN.value, plugin_id)
        if not self._repo.delete_plugin(plugin_id):
            raise not_found("Plugin not found.")
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="plugin.deleted",
            target_type="plugin",
            target_id=plugin_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    # --- MCP Servers ---
    def list_mcp_servers(self, principal: Principal) -> list[McpServerResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [self._mcp(r) for r in self._repo.list_mcp_servers()]

    def get_mcp_server(self, principal: Principal, server_id: str) -> McpServerResponse:
        require_role(principal.role, UserRole.VIEWER)
        row = self._repo.get_mcp_server(server_id)
        if not row:
            raise not_found("MCP server not found.")
        return self._mcp(row)

    def create_mcp_server(
        self,
        principal: Principal,
        payload: McpServerCreateRequest,
    ) -> McpServerResponse:
        require_role(principal.role, UserRole.ADMIN)
        if self._repo.get_mcp_by_name(payload.name.strip()):
            raise conflict(f"MCP server '{payload.name.strip()}' already exists.")
        safe_endpoint = self._validate_mcp_target(payload.transport, payload.endpoint, payload.args)
        row = self._repo.create_mcp_server(
            name=payload.name.strip(),
            transport=payload.transport.value,
            endpoint=safe_endpoint,
            args=payload.args,
            env_keys=payload.env_keys,
            timeout_sec=payload.timeout_sec,
        )
        server = self._mcp(row)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.created",
            target_type="mcp_server",
            target_id=server.id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return server

    def update_mcp_server(
        self,
        principal: Principal,
        server_id: str,
        payload: McpServerUpdateRequest,
    ) -> McpServerResponse:
        require_role(principal.role, UserRole.ADMIN)
        existing = self._repo.get_mcp_server(server_id)
        if not existing:
            raise not_found("MCP server not found.")

        new_name = payload.name.strip() if payload.name is not None else str(existing["name"])
        if new_name != str(existing["name"]) and self._repo.get_mcp_by_name(new_name):
            raise conflict(f"MCP server '{new_name}' already exists.")

        transport = McpTransport(str(existing["transport"]))
        new_endpoint = (
            payload.endpoint if payload.endpoint is not None else str(existing["endpoint"])
        )
        new_args = (
            payload.args
            if payload.args is not None
            else list(json.loads(str(existing["args_json"])))
        )
        safe_endpoint = self._validate_mcp_target(transport, new_endpoint, new_args)

        row = self._repo.update_mcp_server(
            server_id,
            name=new_name,
            endpoint=safe_endpoint,
            args=new_args,
            env_keys=(
                payload.env_keys
                if payload.env_keys is not None
                else list(json.loads(str(existing["env_keys_json"])))
            ),
            timeout_sec=(
                payload.timeout_sec
                if payload.timeout_sec is not None
                else int(existing["timeout_sec"])
            ),
        )
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.updated",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._mcp(row)

    def delete_mcp_server(self, principal: Principal, server_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        self._mcp_manager.clear_secrets(server_id)
        self._tool_registry.unregister_by_source(ToolSourceType.MCP.value, server_id)
        if not self._repo.delete_mcp_server(server_id):
            raise not_found("MCP server not found.")
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.deleted",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    def set_mcp_secret(
        self,
        principal: Principal,
        server_id: str,
        token: str,
        env_key: str | None = None,
    ) -> McpSecretStatusResponse:
        require_role(principal.role, UserRole.ADMIN)
        row = self._repo.get_mcp_server(server_id)
        if not row:
            raise not_found("MCP server not found.")
        is_stdio = str(row["transport"]) == McpTransport.STDIO.value
        if is_stdio and env_key not in json.loads(str(row["env_keys_json"])):
            raise validation_error("Choose one of the variables listed for this server.")
        if not is_stdio and env_key:
            raise validation_error("An HTTP server takes a token, not a variable.")
        if not token.strip():
            raise validation_error("Enter a value.")
        hint = self._mcp_manager.store_secret(server_id, token.strip(), env_key)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.secret_updated",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return McpSecretStatusResponse(server_id=server_id, configured=True, hint=hint)

    def delete_mcp_secret(self, principal: Principal, server_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        if not self._repo.get_mcp_server(server_id):
            raise not_found("MCP server not found.")
        self._mcp_manager.clear_secrets(server_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.secret_deleted",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    async def connect_mcp_server(self, principal: Principal, server_id: str) -> McpSyncResponse:
        require_role(principal.role, UserRole.ADMIN)
        synced = await self._mcp_manager.connect_and_sync(server_id)
        row = self._repo.get_mcp_server(server_id)
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.connected",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"synced_tools": len(synced)},
        )
        return McpSyncResponse(server=self._mcp(row), synced_tools=synced)

    def disconnect_mcp_server(self, principal: Principal, server_id: str) -> McpServerResponse:
        require_role(principal.role, UserRole.ADMIN)
        self._mcp_manager.disconnect(server_id)
        row = self._repo.get_mcp_server(server_id)
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="mcp.disconnected",
            target_type="mcp_server",
            target_id=server_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._mcp(row)

    async def sync_mcp_tools(self, principal: Principal, server_id: str) -> McpSyncResponse:
        return await self.connect_mcp_server(principal, server_id)

    # --- Tools ---
    def list_tools(
        self,
        principal: Principal,
        *,
        source_type: str | None = None,
        source_id: str | None = None,
    ) -> list[RegisteredToolResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [
            self._tool(r)
            for r in self._repo.list_tools(source_type=source_type, source_id=source_id)
            if str(r["name"]) not in SYSTEM_TOOL_NAMES
        ]

    def update_tool(
        self,
        principal: Principal,
        tool_id: str,
        payload: ToolUpdateRequest,
    ) -> RegisteredToolResponse:
        require_role(principal.role, UserRole.ADMIN)
        existing = self._repo.get_tool(tool_id)
        if not existing:
            raise not_found("Tool not found.")
        row = self._repo.update_tool(
            tool_id,
            enabled=payload.enabled if payload.enabled is not None else bool(existing["enabled"]),
            timeout_sec=(
                payload.timeout_sec
                if payload.timeout_sec is not None
                else int(existing["timeout_sec"])
            ),
            max_output_bytes=(
                payload.max_output_bytes
                if payload.max_output_bytes is not None
                else int(existing["max_output_bytes"])
            ),
        )
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="tool.updated",
            target_type="tool",
            target_id=tool_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._tool(row)

    async def invoke_agent_tool(
        self,
        principal: Principal,
        agent_id: str,
        payload: ToolInvokeRequest,
    ) -> ToolInvocationResponse:
        require_role(principal.role, UserRole.OPERATOR)
        result = await self._tool_executor.execute(
            agent_id=agent_id,
            tool_name=payload.tool_name,
            arguments=payload.arguments,
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            run_id=payload.run_id,
            principal=principal,
        )
        return ToolInvocationResponse(
            tool_name=result.tool_name,
            status=result.status,
            output=result.output,
            truncated=result.truncated,
            duration_ms=result.duration_ms,
            error_code=result.error_code,
            error_message=result.error_message,
        )

    def list_tool_history(
        self,
        principal: Principal,
        *,
        agent_id: str | None = None,
        limit: int = 50,
    ) -> list[LogEntryResponse]:
        require_role(principal.role, UserRole.VIEWER)
        rows = self._system.query_logs(
            category="tool",
            agent_id=agent_id,
            limit=limit,
            include_system_agent=can_use_system_agent(principal),
        )
        return [_log_entry_from_row(r) for r in rows]
