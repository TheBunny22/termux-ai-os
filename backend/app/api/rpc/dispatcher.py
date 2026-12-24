"""JSON-RPC 2.0 endpoint delegating strictly to the shared internal services."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.api.dependencies import (
    get_agent_service,
    get_approval_service,
    get_conversation_service,
    get_extension_service,
    get_provider_service,
    get_run_service,
    get_skill_service,
    get_system_action_service,
    get_system_agent_service,
    get_system_service,
    require_principal,
)
from app.domain.errors import AppError
from app.schemas.agents import AgentCreateRequest, AgentUpdateRequest
from app.schemas.control import ControlDecisionRequest, ControlSettingsRequest
from app.schemas.conversations import ConversationUpdateRequest
from app.schemas.extensions import ToolInvokeRequest
from app.schemas.runs import ApprovalDecisionRequest, RunCreateRequest
from app.schemas.skills import AgentSkillsUpdateRequest, SkillApproveRequest
from app.schemas.system import SystemSettingsUpdateRequest
from app.security.rbac import require_scope
from app.services.principal import Principal

router = APIRouter(tags=["json-rpc"])

_MAX_BATCH_SIZE = 20

_ERROR_CODE_MAP: dict[str, int] = {
    "PARSE_ERROR": -32700,
    "INVALID_REQUEST": -32600,
    "METHOD_NOT_FOUND": -32601,
    "VALIDATION_ERROR": -32602,
    "INTERNAL_ERROR": -32603,
    "UNAUTHENTICATED": -32001,
    "FORBIDDEN": -32002,
    "NOT_FOUND": -32003,
    "CONFLICT": -32004,
    "RATE_LIMITED": -32005,
    "POLICY_DENIED": -32006,
    "PROVIDER_ERROR": -32007,
    "RUNTIME_ERROR": -32008,
    "CAPACITY_EXCEEDED": -32009,
    "NOT_IMPLEMENTED": -32010,
    "PROVIDER_AUTH_ERROR": -32011,
    "PROVIDER_RATE_LIMITED": -32012,
    "PROVIDER_SECRET_MISSING": -32013,
    "PROVIDER_DISABLED": -32014,
    "MCP_ERROR": -32015,
    "MCP_TIMEOUT": -32016,
    "PLUGIN_INVALID": -32017,
    "PLUGIN_LOAD_ERROR": -32018,
    "TOOL_STEP_LIMIT": -32019,
    "MEMORY_EMPTY": -32020,
    "TOKEN_LIMIT": -32021,
}

RpcHandler = Callable[[Request, Principal, dict[str, Any]], Awaitable[Any]]


def _rpc_error(
    req_id: Any, code: int, message: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _to_jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_to_jsonable(item) for item in value]
    return value


def _req_str(params: dict[str, Any], key: str) -> str:
    val = params.get(key)
    if not isinstance(val, str) or not val.strip():
        raise AppError("VALIDATION_ERROR", f"Parameter '{key}' must be a non-empty string.", 422)
    return val.strip()


def _opt_str(params: dict[str, Any], key: str) -> str | None:
    return _req_str(params, key) if params.get(key) is not None else None


async def _system_overview(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_service(req).get_overview(p)


async def _system_metrics(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_service(req).get_metrics(p)


async def _system_info(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_service(req).get_info(p)


async def _agent_list(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_agent_service(req).list_agents(
        p,
        state=params.get("state") if isinstance(params.get("state"), str) else None,
        query=params.get("q") if isinstance(params.get("q"), str) else None,
    )


async def _agent_get(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_agent_service(req).get_agent(p, _req_str(params, "agent_id"))


async def _agent_create(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = AgentCreateRequest.model_validate(params)
    return get_agent_service(req).create_agent(p, payload)


async def _agent_update(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    agent_id = _req_str(params, "agent_id")
    raw = {k: v for k, v in params.items() if k != "agent_id"}
    payload = AgentUpdateRequest.model_validate(raw)
    return get_agent_service(req).update_agent(p, agent_id, payload)


async def _agent_delete(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    get_agent_service(req).delete_agent(p, _req_str(params, "agent_id"))
    return {"deleted": True}


async def _agent_start(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_agent_service(req).start_agent(p, _req_str(params, "agent_id"))


async def _agent_stop(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_agent_service(req).stop_agent(p, _req_str(params, "agent_id"))


async def _agent_restart(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_agent_service(req).restart_agent(p, _req_str(params, "agent_id"))


async def _agent_disable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_agent_service(req).disable_agent(p, _req_str(params, "agent_id"))


async def _agent_enable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_agent_service(req).enable_agent(p, _req_str(params, "agent_id"))


async def _agent_processes(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_agent_service(req).list_processes(p, _req_str(params, "agent_id"))


async def _agent_messages(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_run_service(req).list_messages(
        p, _req_str(params, "agent_id"), _opt_str(params, "conversation_id")
    )


async def _conversation_list(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_conversation_service(req).list_conversations(p, _req_str(params, "agent_id"))


async def _conversation_create(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_conversation_service(req).create_conversation(p, _req_str(params, "agent_id"))


async def _conversation_rename(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_conversation_service(req).rename_conversation(
        p,
        _req_str(params, "agent_id"),
        _req_str(params, "conversation_id"),
        ConversationUpdateRequest(title=_req_str(params, "title")),
    )


async def _conversation_delete(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    get_conversation_service(req).delete_conversation(
        p, _req_str(params, "agent_id"), _req_str(params, "conversation_id")
    )
    return {"deleted": True}


async def _run_create(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    agent_id = _req_str(params, "agent_id")
    payload = RunCreateRequest(
        input_text=_req_str(params, "input_text"),
        conversation_id=_opt_str(params, "conversation_id"),
    )
    return get_run_service(req).create_run(p, agent_id, payload)


async def _run_list(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_run_service(req).list_runs(
        p, _req_str(params, "agent_id"), _opt_str(params, "conversation_id")
    )


async def _run_get(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_run_service(req).get_run(p, _req_str(params, "agent_id"), _req_str(params, "run_id"))


async def _run_cancel(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_run_service(req).cancel_run(
        p, _req_str(params, "agent_id"), _req_str(params, "run_id")
    )


async def _approval_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_approval_service(req).list_pending(p)


async def _approval_decide(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    decision = ApprovalDecisionRequest.model_validate({"approve": params.get("approve")})
    return get_approval_service(req).decide(p, _req_str(params, "approval_id"), decision.approve)


async def _provider_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_provider_service(req).list_providers(p)


async def _provider_test(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_provider_service(req).test_provider(p, _req_str(params, "provider_id"))


async def _provider_models(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_provider_service(req).list_models(p, _req_str(params, "provider_id"))


async def _plugin_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_extension_service(req).list_plugins(p)


async def _plugin_enable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_extension_service(req).set_plugin_enabled(p, _req_str(params, "plugin_id"), True)


async def _plugin_disable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_extension_service(req).set_plugin_enabled(p, _req_str(params, "plugin_id"), False)


async def _plugin_reload(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_extension_service(req).reload_plugin(p, _req_str(params, "plugin_id"))


async def _skill_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_skill_service(req).list_skills(p)


async def _skill_get(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_skill_service(req).get_skill(p, _req_str(params, "skill_id"))


async def _skill_discover(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_skill_service(req).discover(p)


async def _skill_enable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = SkillApproveRequest.model_validate(params)
    return get_skill_service(req).approve(p, _req_str(params, "skill_id"), payload.content_hash)


async def _skill_disable(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_skill_service(req).disable(p, _req_str(params, "skill_id"))


async def _agent_skills_list(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return get_skill_service(req).list_agent_skills(p, _req_str(params, "agent_id"))


async def _agent_skills_set(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = AgentSkillsUpdateRequest.model_validate(params)
    return get_skill_service(req).set_agent_skills(
        p, _req_str(params, "agent_id"), payload.skill_ids
    )


async def _mcp_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_extension_service(req).list_mcp_servers(p)


async def _mcp_sync_tools(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_extension_service(req).sync_mcp_tools(p, _req_str(params, "server_id"))


async def _tool_list(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_extension_service(req).list_tools(p)


async def _tool_invoke(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    agent_id = _req_str(params, "agent_id")
    raw_args = params.get("arguments") or {}
    if not isinstance(raw_args, dict):
        raise AppError("VALIDATION_ERROR", "Parameter 'arguments' must be a JSON object.", 422)
    run_id = params.get("run_id") if isinstance(params.get("run_id"), str) else None
    payload = ToolInvokeRequest(
        tool_name=_req_str(params, "tool_name"),
        arguments=raw_args,
        run_id=run_id,
    )
    return await get_extension_service(req).invoke_agent_tool(p, agent_id, payload)


async def _tool_history(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    limit_raw = params.get("limit", 50)
    limit = int(limit_raw) if isinstance(limit_raw, int) else 50
    agent_id = params.get("agent_id") if isinstance(params.get("agent_id"), str) else None
    return get_extension_service(req).list_tool_history(
        p, agent_id=agent_id, limit=max(1, min(200, limit))
    )


async def _logs_query(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    limit_raw = params.get("limit", 50)
    limit = int(limit_raw) if isinstance(limit_raw, int) else 50
    before_raw = params.get("before_id")
    before_id = int(before_raw) if isinstance(before_raw, int) else None
    return get_system_service(req).query_logs(
        p,
        level=params.get("level") if isinstance(params.get("level"), str) else None,
        category=params.get("category") if isinstance(params.get("category"), str) else None,
        agent_id=params.get("agent_id") if isinstance(params.get("agent_id"), str) else None,
        query=params.get("q") if isinstance(params.get("q"), str) else None,
        before_id=before_id,
        limit=max(1, min(200, limit)),
    )


async def _audit_query(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    limit_raw = params.get("limit", 50)
    limit = int(limit_raw) if isinstance(limit_raw, int) else 50
    return get_system_service(req).query_audit(p, limit=max(1, min(200, limit)))


async def _settings_get(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_service(req).get_settings(p)


async def _settings_update(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = SystemSettingsUpdateRequest.model_validate(params)
    return get_system_service(req).update_settings(p, payload)


async def _control_get(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_agent_service(req).get_status(p)


async def _control_configure(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = ControlSettingsRequest.model_validate(params)
    return await get_system_agent_service(req).configure(p, payload)


async def _control_actions(req: Request, p: Principal, _params: dict[str, Any]) -> Any:
    return get_system_action_service(req).list_actions(p)


async def _control_action_decide(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    payload = ControlDecisionRequest.model_validate(params)
    return await get_system_action_service(req).decide(
        p, str(params.get("action_id") or ""), payload.approve
    )


async def _control_action_undo(req: Request, p: Principal, params: dict[str, Any]) -> Any:
    return await get_system_action_service(req).undo(p, str(params.get("action_id") or ""))


_METHODS: dict[str, RpcHandler] = {
    "control.get": _control_get,
    "control.configure": _control_configure,
    "control.action.list": _control_actions,
    "control.action.decide": _control_action_decide,
    "control.action.undo": _control_action_undo,
    "system.overview": _system_overview,
    "system.metrics": _system_metrics,
    "system.info": _system_info,
    "agent.list": _agent_list,
    "agent.get": _agent_get,
    "agent.create": _agent_create,
    "agent.update": _agent_update,
    "agent.delete": _agent_delete,
    "agent.start": _agent_start,
    "agent.stop": _agent_stop,
    "agent.restart": _agent_restart,
    "agent.disable": _agent_disable,
    "agent.enable": _agent_enable,
    "agent.processes.list": _agent_processes,
    "agent.messages.list": _agent_messages,
    "agent.conversation.list": _conversation_list,
    "agent.conversation.create": _conversation_create,
    "agent.conversation.rename": _conversation_rename,
    "agent.conversation.delete": _conversation_delete,
    "agent.run.create": _run_create,
    "agent.run.list": _run_list,
    "agent.run.get": _run_get,
    "agent.run.cancel": _run_cancel,
    "approval.list": _approval_list,
    "approval.decide": _approval_decide,
    "provider.list": _provider_list,
    "provider.test": _provider_test,
    "provider.models.list": _provider_models,
    "plugin.list": _plugin_list,
    "plugin.enable": _plugin_enable,
    "plugin.disable": _plugin_disable,
    "plugin.reload": _plugin_reload,
    "skill.list": _skill_list,
    "skill.get": _skill_get,
    "skill.discover": _skill_discover,
    "skill.enable": _skill_enable,
    "skill.disable": _skill_disable,
    "agent.skills.list": _agent_skills_list,
    "agent.skills.set": _agent_skills_set,
    "mcp.list": _mcp_list,
    "mcp.syncTools": _mcp_sync_tools,
    "tool.list": _tool_list,
    "tool.invoke": _tool_invoke,
    "tool.history": _tool_history,
    "logs.query": _logs_query,
    "audit.query": _audit_query,
    "settings.get": _settings_get,
    "settings.update": _settings_update,
}


_METHOD_SCOPES: dict[str, str] = {
    "system.overview": "settings:read",
    "system.metrics": "settings:read",
    "system.info": "settings:read",
    "agent.list": "agents:read",
    "agent.get": "agents:read",
    "agent.create": "agents:control",
    "agent.update": "agents:control",
    "agent.delete": "agents:control",
    "agent.start": "agents:control",
    "agent.stop": "agents:control",
    "agent.restart": "agents:control",
    "agent.disable": "agents:control",
    "agent.enable": "agents:control",
    "agent.processes.list": "agents:read",
    "agent.messages.list": "agents:read",
    "agent.conversation.list": "agents:read",
    "agent.conversation.create": "runs:execute",
    "agent.conversation.rename": "runs:execute",
    "agent.conversation.delete": "runs:execute",
    "agent.run.create": "runs:execute",
    "agent.run.list": "agents:read",
    "agent.run.get": "agents:read",
    "agent.run.cancel": "runs:execute",
    "approval.list": "agents:read",
    "approval.decide": "approvals:decide",
    "provider.list": "providers:read",
    "provider.test": "providers:read",
    "provider.models.list": "providers:read",
    "plugin.list": "tools:read",
    "plugin.enable": "tools:control",
    "plugin.disable": "tools:control",
    "plugin.reload": "tools:control",
    "skill.list": "tools:read",
    "skill.get": "tools:read",
    "skill.discover": "tools:control",
    "skill.enable": "tools:control",
    "skill.disable": "tools:control",
    "agent.skills.list": "agents:read",
    "agent.skills.set": "agents:control",
    "mcp.list": "tools:read",
    "mcp.syncTools": "tools:control",
    "tool.list": "tools:read",
    "tool.invoke": "tools:control",
    "tool.history": "tools:read",
    "logs.query": "logs:read",
    "audit.query": "settings:control",
    "settings.get": "settings:read",
    "settings.update": "settings:control",
}


async def _dispatch_one(
    request: Request,
    principal: Principal,
    item: Any,
) -> dict[str, Any]:
    if not isinstance(item, dict):
        return _rpc_error(None, -32600, "Invalid JSON-RPC request object.")
    req_id = item.get("id")
    if item.get("jsonrpc") != "2.0" or not isinstance(item.get("method"), str):
        return _rpc_error(req_id, -32600, "Invalid JSON-RPC 2.0 envelope.")
    method = str(item["method"])
    params = item.get("params") or {}
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "Params must be a JSON object.")

    handler = _METHODS.get(method)
    if handler is None:
        return _rpc_error(req_id, -32601, f"Method '{method}' not found.")

    try:
        required_scope = _METHOD_SCOPES.get(method)
        if required_scope is not None:
            require_scope(principal.scopes, required_scope)
        result = await handler(request, principal, params)
        return _rpc_result(req_id, _to_jsonable(result))
    except ValidationError as exc:
        issues = [
            {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", ""))} for e in exc.errors()
        ]
        return _rpc_error(req_id, -32602, "Validation failed.", {"issues": issues})
    except AppError as exc:
        rpc_code = _ERROR_CODE_MAP.get(exc.code, -32603)
        return _rpc_error(req_id, rpc_code, exc.message, {"domain_code": exc.code})
    except Exception:
        return _rpc_error(req_id, -32603, "Internal server error.")


@router.post("/rpc")
async def json_rpc_endpoint(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> JSONResponse:
    raw = await request.body()
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JSONResponse(status_code=400, content=_rpc_error(None, -32700, "Parse error."))

    if isinstance(body, list):
        if len(body) == 0:
            return JSONResponse(
                status_code=400,
                content=_rpc_error(None, -32600, "Batch must not be empty."),
            )
        if len(body) > _MAX_BATCH_SIZE:
            return JSONResponse(
                status_code=400,
                content=_rpc_error(
                    None,
                    -32600,
                    f"Batch exceeds maximum allowed size ({_MAX_BATCH_SIZE}).",
                ),
            )
        responses = [await _dispatch_one(request, principal, item) for item in body]
        return JSONResponse(status_code=200, content=responses)

    response = await _dispatch_one(request, principal, body)
    return JSONResponse(status_code=200, content=response)
