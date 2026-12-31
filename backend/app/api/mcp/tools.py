"""Declarative read-only Tier 1 MCP tools delegating to internal services."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Request

from app.adapters.ponytail import PONYTAIL_LEVELS, PonytailLevel, get_ponytail_status
from app.api.dependencies import (
    get_agent_service,
    get_extension_service,
    get_provider_service,
    get_run_service,
    get_system_service,
)
from app.domain.enums import UserRole
from app.domain.errors import validation_error
from app.services.principal import Principal

ToolHandler = Callable[[Request, Principal, dict[str, Any]], Any]


@dataclass(frozen=True)
class McpToolSpec:
    """Versioned tool contract exposed over the inbound MCP adapter."""

    name: str
    description: str
    required_scope: str
    min_role: UserRole
    input_schema: dict[str, Any]
    handler: ToolHandler
    read_only: bool = True
    destructive_hint: bool = False
    tier: int = 1


def _to_jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    return value


def validate_tool_arguments(schema: dict[str, Any], arguments: Any) -> dict[str, Any]:
    """Strictly validate MCP tool arguments (type, required, enum, bounds, unknown keys)."""
    if not isinstance(arguments, dict):
        raise validation_error("Tool arguments must be a JSON object.")

    props: dict[str, Any] = schema.get("properties", {})
    if schema.get("additionalProperties") is False:
        unknown = sorted(set(arguments.keys()) - set(props.keys()))
        if unknown:
            raise validation_error(f"Unexpected argument(s): {', '.join(unknown)}.")

    required: list[str] = schema.get("required", [])
    missing = [key for key in required if key not in arguments]
    if missing:
        raise validation_error(f"Missing required argument(s): {', '.join(missing)}.")

    for key, val in arguments.items():
        spec = props.get(key)
        if not isinstance(spec, dict):
            continue
        expected_type = spec.get("type")
        if expected_type == "string":
            if not isinstance(val, str):
                raise validation_error(f"Argument '{key}' must be a string.")
            if spec.get("minLength") is not None and len(val.strip()) < int(spec["minLength"]):
                raise validation_error(f"Argument '{key}' must not be empty.")
            if spec.get("maxLength") is not None and len(val) > int(spec["maxLength"]):
                raise validation_error(
                    f"Argument '{key}' exceeds max length ({spec['maxLength']})."
                )
        elif expected_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                raise validation_error(f"Argument '{key}' must be an integer.")
            if spec.get("minimum") is not None and val < int(spec["minimum"]):
                raise validation_error(f"Argument '{key}' must be >= {spec['minimum']}.")
            if spec.get("maximum") is not None and val > int(spec["maximum"]):
                raise validation_error(f"Argument '{key}' must be <= {spec['maximum']}.")
        elif expected_type == "boolean" and not isinstance(val, bool):
            raise validation_error(f"Argument '{key}' must be a boolean.")
        elif expected_type == "array":
            if not isinstance(val, list):
                raise validation_error(f"Argument '{key}' must be an array.")
            max_items = spec.get("maxItems")
            if max_items is not None and len(val) > int(max_items):
                raise validation_error(f"Argument '{key}' exceeds max items ({max_items}).")
            item_spec = spec.get("items")
            if isinstance(item_spec, dict) and item_spec.get("type") == "string":
                for item in val:
                    if not isinstance(item, str):
                        raise validation_error(f"All items in '{key}' must be strings.")

        allowed_enum = spec.get("enum")
        if isinstance(allowed_enum, list) and val not in allowed_enum:
            raise validation_error(f"Argument '{key}' must be one of {allowed_enum}.")

    return arguments


def _empty_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def _agent_id_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "minLength": 1, "maxLength": 128},
        },
        "required": ["agent_id"],
        "additionalProperties": False,
    }


def _system_overview(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_system_service(req).get_overview(p)


def _system_info(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_system_service(req).get_info(p)


def _system_metrics(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_system_service(req).get_metrics(p)


def _agents_list(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_agent_service(req).list_agents(
        p,
        state=args.get("state"),
        provider_id=args.get("provider_id"),
        query=args.get("q"),
        limit=int(args.get("limit", 50)),
        offset=int(args.get("offset", 0)),
    )


def _agent_get(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_agent_service(req).get_agent(p, str(args["agent_id"]).strip())


def _agent_processes(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_agent_service(req).list_processes(p, str(args["agent_id"]).strip())


def _agent_runs_list(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_run_service(req).list_runs(p, str(args["agent_id"]).strip())


def _agent_run_get(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_run_service(req).get_run(
        p,
        str(args["agent_id"]).strip(),
        str(args["run_id"]).strip(),
    )


def _agent_messages_list(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_run_service(req).list_messages(p, str(args["agent_id"]).strip())


def _providers_list(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_provider_service(req).list_providers(p)


async def _provider_models(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return await get_provider_service(req).list_models(p, str(args["provider_id"]).strip())


def _plugins_list(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_extension_service(req).list_plugins(p)


def _mcp_servers_list(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_extension_service(req).list_mcp_servers(p)


def _tools_list(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    return get_extension_service(req).list_tools(p)


def _tool_history(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_extension_service(req).list_tool_history(
        p,
        agent_id=args.get("agent_id"),
        limit=int(args.get("limit", 50)),
    )


def _logs_query(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    return get_system_service(req).query_logs(
        p,
        level=args.get("level"),
        category=args.get("category"),
        agent_id=args.get("agent_id"),
        query=args.get("q"),
        before_id=args.get("before_id"),
        limit=int(args.get("limit", 50)),
    )


def _ponytail_status(_req: Request, _p: Principal, args: dict[str, Any]) -> Any:
    level: PonytailLevel = args.get("level", "full")
    include_ruleset = bool(args.get("include_ruleset", False))
    return get_ponytail_status(level=level, include_ruleset=include_ruleset)


async def invoke_spec(spec: McpToolSpec, req: Request, p: Principal, args: dict[str, Any]) -> Any:
    result = spec.handler(req, p, args)
    if inspect.isawaitable(result):
        result = await result
    return _to_jsonable(result)


READ_ONLY_TOOLS: tuple[McpToolSpec, ...] = (
    McpToolSpec(
        name="system_overview",
        description="Read dashboard overview counts (agents, providers, plugins, MCP, tools).",
        required_scope="settings:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_system_overview,
    ),
    McpToolSpec(
        name="system_info",
        description="Read non-secret runtime metadata (environment, Python, SQLite size, Termux).",
        required_scope="settings:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_system_info,
    ),
    McpToolSpec(
        name="system_metrics",
        description="Read host memory/disk metrics, process RSS, running agents, and active runs.",
        required_scope="settings:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_system_metrics,
    ),
    McpToolSpec(
        name="agents_list",
        description="List registered AI agents with optional state, provider, and search filters.",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "state": {"type": "string", "maxLength": 32},
                "provider_id": {"type": "string", "maxLength": 128},
                "q": {"type": "string", "maxLength": 128},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                "offset": {"type": "integer", "minimum": 0, "maximum": 10000},
            },
            "additionalProperties": False,
        },
        handler=_agents_list,
    ),
    McpToolSpec(
        name="agent_get",
        description="Inspect a single agent's configuration and lifecycle status.",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema=_agent_id_schema(),
        handler=_agent_get,
    ),
    McpToolSpec(
        name="agent_processes",
        description="List supervised worker process history (PID, status, exit codes, heartbeats).",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema=_agent_id_schema(),
        handler=_agent_processes,
    ),
    McpToolSpec(
        name="agent_runs_list",
        description="List runs executed by an agent.",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema=_agent_id_schema(),
        handler=_agent_runs_list,
    ),
    McpToolSpec(
        name="agent_run_get",
        description="Inspect a specific agent run (status, usage, latency, sanitized error).",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "minLength": 1, "maxLength": 128},
                "run_id": {"type": "string", "minLength": 1, "maxLength": 128},
            },
            "required": ["agent_id", "run_id"],
            "additionalProperties": False,
        },
        handler=_agent_run_get,
    ),
    McpToolSpec(
        name="agent_messages_list",
        description="List persisted conversation messages for an agent.",
        required_scope="agents:read",
        min_role=UserRole.VIEWER,
        input_schema=_agent_id_schema(),
        handler=_agent_messages_list,
    ),
    McpToolSpec(
        name="providers_list",
        description="List configured model providers (metadata and masked hint only; no secrets).",
        required_scope="providers:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_providers_list,
    ),
    McpToolSpec(
        name="provider_models",
        description="Fetch normalized model list from a configured provider.",
        required_scope="providers:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "provider_id": {"type": "string", "minLength": 1, "maxLength": 128},
            },
            "required": ["provider_id"],
            "additionalProperties": False,
        },
        handler=_provider_models,
    ),
    McpToolSpec(
        name="plugins_list",
        description="List discovered/approved Python plugins and integrity status.",
        required_scope="tools:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_plugins_list,
    ),
    McpToolSpec(
        name="mcp_servers_list",
        description="List configured outbound MCP servers and connection status (no secrets).",
        required_scope="tools:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_mcp_servers_list,
    ),
    McpToolSpec(
        name="tools_list",
        description="List tools registered in the unified tool catalog (builtin, plugin, mcp).",
        required_scope="tools:read",
        min_role=UserRole.VIEWER,
        input_schema=_empty_schema(),
        handler=_tools_list,
    ),
    McpToolSpec(
        name="tool_history",
        description="Query recent tool execution history from event logs.",
        required_scope="tools:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "maxLength": 128},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "additionalProperties": False,
        },
        handler=_tool_history,
    ),
    McpToolSpec(
        name="logs_query",
        description="Query structured operational event logs (never exposes raw secrets).",
        required_scope="logs:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "level": {
                    "type": "string",
                    "enum": ["debug", "info", "warning", "error", "critical"],
                },
                "category": {"type": "string", "maxLength": 64},
                "agent_id": {"type": "string", "maxLength": 128},
                "q": {"type": "string", "maxLength": 128},
                "before_id": {"type": "integer", "minimum": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "additionalProperties": False,
        },
        handler=_logs_query,
    ),
    McpToolSpec(
        name="ponytail_status",
        description=(
            "Inspect the Ponytail coding-agent ruleset preset status and supported levels "
            "(note: Ponytail is a rules/skills preset, not an MCP server)."
        ),
        required_scope="settings:read",
        min_role=UserRole.VIEWER,
        input_schema={
            "type": "object",
            "properties": {
                "level": {"type": "string", "enum": list(PONYTAIL_LEVELS)},
                "include_ruleset": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        handler=_ponytail_status,
    ),
)

TOOL_MAP: dict[str, McpToolSpec] = {spec.name: spec for spec in READ_ONLY_TOOLS}
