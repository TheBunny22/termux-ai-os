"""Mandatory permission-checked, timeout-enforced tool execution gateway."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.db.repositories.agents import AgentRepository
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import PermissionScopeType, ToolSourceType
from app.domain.errors import AppError, not_found, policy_denied, validation_error
from app.events.bus import EventBus
from app.security.path_guard import resolve_within_root
from app.security.redaction import redact_mapping, redact_text
from app.services.agent_access import SYSTEM_TOOL_NAMES, can_use_system_agent
from app.services.principal import Principal
from app.tools.base import ToolExecutionContext, ToolInvocationResult
from app.tools.registry import ToolRegistry


def _matches_json_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _validate_args(schema: dict[str, Any], arguments: dict[str, Any]) -> None:
    """Validate that tool arguments are a dict matching required keys and basic property types."""
    if not isinstance(arguments, dict):
        raise validation_error("Tool arguments must be a JSON object.")

    required = schema.get("required", [])
    if isinstance(required, list):
        missing = [str(k) for k in required if k not in arguments]
        if missing:
            raise validation_error(f"Missing required tool argument(s): {', '.join(missing)}.")

    properties = schema.get("properties", {})
    if isinstance(properties, dict):
        for key, prop_schema in properties.items():
            if key not in arguments or not isinstance(prop_schema, dict):
                continue
            expected_type = prop_schema.get("type")
            if isinstance(expected_type, str) and not _matches_json_type(
                arguments[key], expected_type
            ):
                raise validation_error(f"Tool argument '{key}' must be of type '{expected_type}'.")


class ToolExecutor:
    """Single security enforcement boundary for ALL builtin, plugin, and MCP tools."""

    def __init__(
        self,
        settings: Settings,
        registry: ToolRegistry,
        agent_repo: AgentRepository,
        ext_repo: ExtensionRepository,
        system_repo: SystemRepository,
        event_bus: EventBus | None = None,
        refresh_principal: Callable[[Principal], Principal | None] = lambda _: None,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._agents = agent_repo
        self._ext = ext_repo
        self._system = system_repo
        self._bus = event_bus
        self._refresh_principal = refresh_principal

    def _check_permissions(
        self,
        *,
        agent_id: str,
        tool_name: str,
        source_type: ToolSourceType,
        source_id: str | None,
    ) -> None:
        perms = self._agents.list_permissions(agent_id)
        allowed_map = {
            (str(p["scope_type"]), str(p["resource_id"])): bool(p["allowed"]) for p in perms
        }

        # 1. Explicit per-agent tool grant required (default-deny).
        if not allowed_map.get((PermissionScopeType.TOOL.value, tool_name), False):
            raise policy_denied(f"Agent is not permitted to invoke tool '{tool_name}'.")

        # 2. Plugin tools additionally require explicit plugin assignment.
        if source_type == ToolSourceType.PLUGIN:
            if not source_id:
                raise policy_denied("Plugin tool missing owning plugin ID.")
            plugin_row = self._ext.get_plugin(source_id)
            if not plugin_row or not bool(plugin_row["enabled"]):
                raise policy_denied("Owning plugin is disabled or untrusted.")
            if not allowed_map.get((PermissionScopeType.PLUGIN.value, source_id), False):
                raise policy_denied("Plugin is not assigned to this agent.")

        # 3. MCP tools additionally require explicit MCP server assignment.
        if source_type == ToolSourceType.MCP:
            if not source_id:
                raise policy_denied("MCP tool missing owning server ID.")
            mcp_row = self._ext.get_mcp_server(source_id)
            if not mcp_row or not bool(mcp_row["enabled"]):
                raise policy_denied("Owning MCP server is disabled or disconnected.")
            if not allowed_map.get((PermissionScopeType.MCP_SERVER.value, source_id), False):
                raise policy_denied("MCP server is not assigned to this agent.")

    def _emit(
        self, event_type: str, agent_id: str, run_id: str | None, payload: dict[str, Any]
    ) -> None:
        if self._bus is None:
            return
        full = {"agent_id": agent_id, "run_id": run_id, **payload}
        self._bus.publish(event_type=event_type, channel=f"agent:{agent_id}", payload=full)
        if run_id:
            self._bus.publish(event_type=event_type, channel=f"run:{run_id}", payload=full)

    async def execute(
        self,
        *,
        agent_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        actor_type: str,
        actor_id: str | None,
        run_id: str | None = None,
        principal: Principal | None = None,
    ) -> ToolInvocationResult:
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            raise not_found("Agent not found.")
        is_system = bool(agent_row["is_system"])
        if is_system:
            # It acts for a person, with the rights that person has at this moment.
            principal = self._refresh_principal(principal) if principal else None
            if principal is None or not can_use_system_agent(principal):
                raise policy_denied("Only a signed-in administrator can use the system agent.")
            actor_type, actor_id = principal.audit_actor_type, principal.user_id

        tool_rows = [r for r in self._ext.list_tools() if str(r["name"]) == tool_name]
        if not tool_rows:
            raise not_found(f"Tool '{tool_name}' is not registered.")
        tool_row = tool_rows[0]

        source_type = ToolSourceType(str(tool_row["source_type"]))
        source_id = str(tool_row["source_id"]) if tool_row["source_id"] else None
        if not bool(tool_row["enabled"]):
            self._system.append_audit(
                actor_type=actor_type,
                actor_id=actor_id,
                action="tool.denied",
                target_type="tool",
                target_id=tool_name,
                outcome="denied",
                metadata={"agent_id": agent_id, "reason": "globally_disabled"},
            )
            raise policy_denied(f"Tool '{tool_name}' is globally disabled.")

        try:
            if tool_name in SYSTEM_TOOL_NAMES and not is_system:
                raise policy_denied(f"Tool '{tool_name}' is reserved for the system agent.")
            self._check_permissions(
                agent_id=agent_id,
                tool_name=tool_name,
                source_type=source_type,
                source_id=source_id,
            )
        except AppError as exc:
            self._system.append_audit(
                actor_type=actor_type,
                actor_id=actor_id,
                action="tool.denied",
                target_type="tool",
                target_id=tool_name,
                outcome="denied",
                metadata={"agent_id": agent_id, "reason": exc.message},
            )
            raise

        schema = dict(json.loads(str(tool_row["input_schema_json"])))
        _validate_args(schema, arguments)

        handler = self._registry.get_handler(tool_name)
        if handler is None:
            raise AppError(
                "RUNTIME_ERROR",
                f"Tool '{tool_name}' is registered but its handler is not currently loaded.",
                status_code=503,
            )

        workspace_dir = resolve_within_root(self._settings.workspaces_dir, agent_id)
        if workspace_dir is None:
            raise policy_denied("Agent workspace escapes allowed root.")
        workspace_dir.mkdir(parents=True, exist_ok=True)

        timeout_sec = float(int(tool_row["timeout_sec"]))
        max_output_bytes = int(tool_row["max_output_bytes"])
        ctx = ToolExecutionContext(
            agent_id=agent_id,
            workspace_dir=workspace_dir,
            timeout_sec=timeout_sec,
            max_output_bytes=max_output_bytes,
            run_id=run_id,
            principal=principal if is_system else None,
        )

        self._emit(
            "run.tool_call",
            agent_id,
            run_id,
            {"tool_name": tool_name, "arguments": redact_mapping(arguments)},
        )

        started = time.monotonic()
        try:
            raw_output = await asyncio.wait_for(handler(arguments, ctx), timeout=timeout_sec)
            text_out = (
                raw_output
                if isinstance(raw_output, str)
                else json.dumps(raw_output, ensure_ascii=False)
            )
            redacted = redact_text(text_out)
            encoded = redacted.encode("utf-8")
            truncated = len(encoded) > max_output_bytes
            if truncated:
                redacted = encoded[:max_output_bytes].decode("utf-8", errors="ignore")

            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolInvocationResult(
                tool_name=tool_name,
                status="ok",
                output=redacted,
                truncated=truncated,
                duration_ms=duration_ms,
            )
        except TimeoutError:
            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolInvocationResult(
                tool_name=tool_name,
                status="timed_out",
                output="",
                duration_ms=duration_ms,
                error_code="TOOL_TIMEOUT",
                error_message=f"Tool exceeded timeout of {timeout_sec:.0f}s.",
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolInvocationResult(
                tool_name=tool_name,
                status="error",
                output="",
                duration_ms=duration_ms,
                error_code="TOOL_ERROR",
                error_message=redact_text(str(exc))[:300],
            )

        self._system.append_log(
            level="info" if result.status == "ok" else "warning",
            category="tool",
            source=f"tool.{source_type.value}",
            message=f"Tool '{tool_name}' -> {result.status} ({result.duration_ms} ms).",
            agent_id=agent_id,
            run_id=run_id,
            payload={
                "tool_name": tool_name,
                "status": result.status,
                "duration_ms": result.duration_ms,
                "error_code": result.error_code,
            },
        )
        self._system.append_audit(
            actor_type=actor_type,
            actor_id=actor_id,
            action="tool.executed" if result.status == "ok" else "tool.failed",
            target_type="tool",
            target_id=tool_name,
            outcome="success" if result.status == "ok" else "failure",
            metadata={"agent_id": agent_id, "duration_ms": result.duration_ms},
        )
        self._emit(
            "run.tool_result",
            agent_id,
            run_id,
            {
                "tool_name": tool_name,
                "status": result.status,
                "result": result.output[:500] if result.status == "ok" else result.error_message,
                "duration_ms": result.duration_ms,
            },
        )
        return result
