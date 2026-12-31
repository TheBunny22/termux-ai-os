"""Tier 2 Developer Mode MCP tools (env-gated, TTL-bounded, audited, checkpointed)."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import Request

from app.api.dependencies import get_agent_service, get_run_service
from app.api.mcp.dev_guard import (
    COMMAND_ALLOWLIST,
    DevModeState,
    append_dev_audit,
    assert_writable_path,
    build_safe_env,
    resolve_project_path,
)
from app.api.mcp.tools import McpToolSpec
from app.domain.enums import UserRole
from app.domain.errors import policy_denied, validation_error
from app.schemas.agents import AgentCreateRequest, AgentUpdateRequest
from app.schemas.runs import RunCreateRequest
from app.security.redaction import redact_text
from app.services.principal import Principal

_MAX_FILE_BYTES = 524_288
_MAX_CMD_OUTPUT_BYTES = 65_536
_DEFAULT_CMD_TIMEOUT = 30.0
_MAX_CMD_TIMEOUT = 120.0
_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__", "dist", ".mypy_cache"})


def _project_root(req: Request) -> Path:
    configured: Path | None = req.app.state.settings.dev_project_root
    if configured is not None:
        return configured.resolve()
    return Path(__file__).resolve().parents[4]


def _audit_file(req: Request) -> Path:
    data_dir: Path = req.app.state.settings.resolved_data_dir
    return data_dir / "logs" / "dev_mcp_audit.jsonl"


def _dev_state(req: Request) -> DevModeState:
    state: DevModeState = req.app.state.dev_mode_state
    return state


def _require_dev_active(req: Request) -> DevModeState:
    state = _dev_state(req)
    if not state.enabled:
        raise policy_denied("Developer Mode is disabled. Set DEV_MODE=true locally to enable.")
    if not state.is_active():
        raise policy_denied("Developer Mode expired. Restart the server to start a new window.")
    return state


async def _exec(
    argv: list[str],
    *,
    cwd: Path,
    timeout: float = _DEFAULT_CMD_TIMEOUT,
) -> tuple[int, str, bool]:
    bounded = max(1.0, min(float(timeout), _MAX_CMD_TIMEOUT))
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        env=build_safe_env(),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=bounded)
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        raise
    combined = (stdout + (b"\n" + stderr if stderr else b"")).strip()
    truncated = len(combined) > _MAX_CMD_OUTPUT_BYTES
    text = redact_text(combined[:_MAX_CMD_OUTPUT_BYTES].decode("utf-8", errors="replace"))
    return (proc.returncode or 0), text, truncated


async def _ensure_dev_branch(req: Request, root: Path) -> str:
    branch = str(req.app.state.settings.dev_branch)
    rc, current, _ = await _exec(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root)
    if rc != 0:
        raise policy_denied(f"Could not determine git branch: {current}")
    if current.strip() == branch:
        return branch
    rc_chk, _, _ = await _exec(["git", "rev-parse", "--verify", branch], cwd=root)
    cmd = ["git", "checkout", branch] if rc_chk == 0 else ["git", "checkout", "-b", branch]
    rc_sw, out_sw, _ = await _exec(cmd, cwd=root)
    if rc_sw != 0:
        raise policy_denied(f"Failed to switch to branch '{branch}': {out_sw}")
    return branch


async def _checkpoint(req: Request, root: Path, reason: str) -> str | None:
    await _ensure_dev_branch(req, root)
    await _exec(["git", "add", "-A"], cwd=root)
    rc_diff, _, _ = await _exec(["git", "diff", "--cached", "--quiet"], cwd=root)
    if rc_diff != 0:
        await _exec(["git", "commit", "-m", f"chore(ai-dev): checkpoint {reason}"], cwd=root)
    rc_head, sha, _ = await _exec(["git", "rev-parse", "HEAD"], cwd=root)
    head = sha.strip() if rc_head == 0 else None
    if head:
        _dev_state(req).last_checkpoint = head
    return head


def _health_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return int(resp.status) == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


# ── Files ───────────────────────────────────────────────────────────────────
def _file_list(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    sub = str(args.get("path", ".")).strip() or "."
    target, _ = resolve_project_path(root, sub)
    if not target.is_dir():
        raise validation_error(f"'{sub}' is not a directory.")
    entries = sorted(
        str(child.relative_to(root).as_posix())
        for child in target.iterdir()
        if child.name not in _SKIP_DIRS
    )
    return {"path": sub, "entries": entries[:300]}


def _file_read(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    target, rel = resolve_project_path(root, str(args["path"]))
    if not target.is_file():
        raise validation_error(f"File '{rel}' does not exist.")
    if target.stat().st_size > _MAX_FILE_BYTES:
        raise validation_error("File exceeds 512 KiB read limit.")
    content = redact_text(target.read_text(encoding="utf-8", errors="replace"))
    return {"path": rel, "content": content}


def _file_search(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    needle = str(args["query"]).lower()
    sub = str(args.get("path", ".")).strip() or "."
    base, _ = resolve_project_path(root, sub)
    matches: list[dict[str, Any]] = []
    for path in sorted(base.rglob("*")):
        if any(part in _SKIP_DIRS for part in path.parts) or path.is_symlink():
            continue
        if not path.is_file() or path.stat().st_size > _MAX_FILE_BYTES:
            continue
        rel = path.relative_to(root).as_posix()
        try:
            resolve_project_path(root, rel)
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                matches.append({"file": rel, "line": idx, "snippet": redact_text(line[:200])})
                if len(matches) >= 80:
                    return {"matches": matches}
    return {"matches": matches}


async def _file_write(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    target, rel = assert_writable_path(root, str(args["path"]))
    content = str(args["content"])
    encoded = content.encode("utf-8")
    if len(encoded) > _MAX_FILE_BYTES:
        raise validation_error("Content exceeds 512 KiB write limit.")
    checkpoint = await _checkpoint(req, root, f"before write {rel}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encoded)
    append_dev_audit(
        _audit_file(req),
        p,
        tool="file_write",
        outcome="success",
        details={"path": rel, "bytes": len(encoded), "checkpoint": checkpoint},
    )
    return {"written": rel, "bytes": len(encoded), "checkpoint": checkpoint}


async def _file_patch(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    target, rel = assert_writable_path(root, str(args["path"]))
    old = str(args["target"])
    new = str(args["replacement"])
    if not target.is_file():
        raise validation_error(f"File '{rel}' does not exist.")
    text = target.read_text(encoding="utf-8", errors="replace")
    count = text.count(old)
    if count != 1:
        raise validation_error(f"Patch target must match exactly once (matched {count}).")
    checkpoint = await _checkpoint(req, root, f"before patch {rel}")
    updated = text.replace(old, new, 1).encode("utf-8")
    target.write_bytes(updated)
    append_dev_audit(
        _audit_file(req),
        p,
        tool="file_patch",
        outcome="success",
        details={"path": rel, "bytes": len(updated), "checkpoint": checkpoint},
    )
    return {"patched": rel, "bytes": len(updated), "checkpoint": checkpoint}


# ── Agents ──────────────────────────────────────────────────────────────────
def _agent_create(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    res = get_agent_service(req).create_agent(p, AgentCreateRequest.model_validate(args))
    append_dev_audit(_audit_file(req), p, tool="agent_create", outcome="success", details=args)
    return res


def _agent_update(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    agent_id = str(args["agent_id"])
    patch = {k: v for k, v in args.items() if k != "agent_id"}
    res = get_agent_service(req).update_agent(p, agent_id, AgentUpdateRequest.model_validate(patch))
    append_dev_audit(_audit_file(req), p, tool="agent_update", outcome="success", details=args)
    return res


async def _agent_start(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    res = await get_agent_service(req).start_agent(p, str(args["agent_id"]))
    append_dev_audit(_audit_file(req), p, tool="agent_start", outcome="success", details=args)
    return res


async def _agent_stop(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    res = await get_agent_service(req).stop_agent(p, str(args["agent_id"]))
    append_dev_audit(_audit_file(req), p, tool="agent_stop", outcome="success", details=args)
    return res


async def _agent_restart(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    res = await get_agent_service(req).restart_agent(p, str(args["agent_id"]))
    append_dev_audit(_audit_file(req), p, tool="agent_restart", outcome="success", details=args)
    return res


def _agent_message_send(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    res = get_run_service(req).create_run(
        p, str(args["agent_id"]), RunCreateRequest(input_text=str(args["message"]))
    )
    append_dev_audit(
        _audit_file(req),
        p,
        tool="agent_message_send",
        outcome="success",
        details={"agent_id": args["agent_id"]},
    )
    return res


# ── Dev & Git ───────────────────────────────────────────────────────────────
async def _run_tests(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    target = str(args.get("target", "")).strip()
    argv = [sys.executable, "-m", "pytest", "-q"]
    if target:
        _, rel = resolve_project_path(root, target)
        argv.append(rel)
    rc, out, trunc = await _exec(argv, cwd=root / "backend", timeout=90)
    append_dev_audit(
        _audit_file(req), p, tool="run_tests", outcome="ok" if rc == 0 else "fail",
        details={"argv": argv, "exit_code": rc},
    )
    return {"exit_code": rc, "output": out, "truncated": trunc}


async def _run_lint(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    ruff_bin = shutil.which("ruff") or "ruff"
    argv = [ruff_bin, "check", "backend/app", "backend/tests"]
    rc, out, trunc = await _exec(argv, cwd=root, timeout=60)
    append_dev_audit(
        _audit_file(req), p, tool="run_lint", outcome="ok" if rc == 0 else "fail",
        details={"argv": argv, "exit_code": rc},
    )
    return {"exit_code": rc, "output": out, "truncated": trunc}


async def _git_status(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    rc, out, _ = await _exec(["git", "status", "--short", "--branch"], cwd=_project_root(req))
    return {"exit_code": rc, "output": out}


async def _git_diff(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    argv = ["git", "diff"]
    if args.get("path"):
        _, rel = resolve_project_path(root, str(args["path"]))
        argv.extend(["--", rel])
    rc, out, trunc = await _exec(argv, cwd=root)
    return {"exit_code": rc, "output": out, "truncated": trunc}


async def _git_commit(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    branch = await _ensure_dev_branch(req, root)
    msg = str(args["message"]).strip()
    await _exec(["git", "add", "-A"], cwd=root)
    rc, out, _ = await _exec(["git", "commit", "-m", msg], cwd=root)
    append_dev_audit(
        _audit_file(req),
        p,
        tool="git_commit",
        outcome="ok" if rc == 0 else "fail",
        details={"branch": branch, "message": msg, "exit_code": rc},
    )
    return {"branch": branch, "exit_code": rc, "output": out}


async def _git_revert(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    await _ensure_dev_branch(req, root)
    ref = str(args.get("ref", "HEAD")).strip() or "HEAD"
    if ref.startswith("-"):
        raise policy_denied("Invalid git ref.")
    rc, out, _ = await _exec(["git", "revert", "--no-edit", ref], cwd=root)
    append_dev_audit(
        _audit_file(req),
        p,
        tool="git_revert",
        outcome="ok" if rc == 0 else "fail",
        details={"ref": ref, "exit_code": rc},
    )
    return {"exit_code": rc, "output": out}


async def _service_restart(req: Request, p: Principal, _args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    root = _project_root(req)
    state = _dev_state(req)
    health_url = f"http://127.0.0.1:{req.app.state.settings.port}/api/v1/health"
    await _exec(["bash", "scripts/termux/stop.sh"], cwd=root, timeout=30)
    await _exec(["bash", "scripts/termux/start.sh"], cwd=root, timeout=30)

    healthy = False
    for _ in range(5):
        await asyncio.sleep(1.0)
        if _health_ok(health_url):
            healthy = True
            break

    rolled_back = False
    if not healthy and state.last_checkpoint:
        await _exec(["git", "reset", "--hard", state.last_checkpoint], cwd=root)
        await _exec(["bash", "scripts/termux/stop.sh"], cwd=root, timeout=30)
        await _exec(["bash", "scripts/termux/start.sh"], cwd=root, timeout=30)
        rolled_back = True

    append_dev_audit(
        _audit_file(req),
        p,
        tool="service_restart",
        outcome="ok" if healthy else "rolled_back" if rolled_back else "fail",
        details={"healthy": healthy, "rolled_back": rolled_back},
    )
    return {"healthy": healthy, "rolled_back": rolled_back, "checkpoint": state.last_checkpoint}


async def _command_run(req: Request, p: Principal, args: dict[str, Any]) -> Any:
    _require_dev_active(req)
    program = str(args["program"]).strip()
    if program not in COMMAND_ALLOWLIST:
        raise policy_denied(
            f"Program '{program}' is not allowlisted. Allowed: {sorted(COMMAND_ALLOWLIST)}."
        )
    cmd_args = [str(a) for a in args.get("args", [])]
    timeout = float(args.get("timeout_sec", _DEFAULT_CMD_TIMEOUT))
    argv = [program, *cmd_args]
    rc, out, trunc = await _exec(argv, cwd=_project_root(req), timeout=timeout)
    append_dev_audit(
        _audit_file(req),
        p,
        tool="command_run",
        outcome="ok" if rc == 0 else "fail",
        details={"argv": argv, "exit_code": rc},
    )
    return {"exit_code": rc, "output": out, "truncated": trunc}


DEV_TOOL_SPECS: tuple[McpToolSpec, ...] = (
    McpToolSpec(
        name="file_list",
        description="[Dev Tier 2] List entries inside the project root.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string", "maxLength": 400}},
            "additionalProperties": False,
        },
        handler=_file_list,
        read_only=True,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="file_read",
        description="[Dev Tier 2] Read a non-sensitive file inside the project root.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 400}},
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=_file_read,
        read_only=True,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="file_search",
        description="[Dev Tier 2] Search text inside non-sensitive project files.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "path": {"type": "string", "maxLength": 400},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=_file_search,
        read_only=True,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="file_write",
        description="[Dev Tier 2] Write a file on branch ai-dev with automatic checkpoint.",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "minLength": 1, "maxLength": 400},
                "content": {"type": "string", "maxLength": 524288},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
        handler=_file_write,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="file_patch",
        description="[Dev Tier 2] Patch one unique match in a file on ai-dev with checkpoint.",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "minLength": 1, "maxLength": 400},
                "target": {"type": "string", "minLength": 1, "maxLength": 100000},
                "replacement": {"type": "string", "maxLength": 100000},
            },
            "required": ["path", "target", "replacement"],
            "additionalProperties": False,
        },
        handler=_file_patch,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="agent_create",
        description="[Dev Tier 2] Create an agent.",
        required_scope="agents:control",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 2, "maxLength": 64},
                "name": {"type": "string", "minLength": 2, "maxLength": 100},
                "description": {"type": "string", "maxLength": 500},
                "provider_id": {"type": "string", "maxLength": 128},
                "model": {"type": "string", "maxLength": 160},
                "system_prompt": {"type": "string", "maxLength": 16000},
            },
            "required": ["slug", "name"],
            "additionalProperties": False,
        },
        handler=_agent_create,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="agent_update",
        description="[Dev Tier 2] Update an agent.",
        required_scope="agents:control",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "minLength": 1, "maxLength": 128},
                "name": {"type": "string", "minLength": 2, "maxLength": 100},
                "description": {"type": "string", "maxLength": 500},
                "model": {"type": "string", "maxLength": 160},
                "system_prompt": {"type": "string", "maxLength": 16000},
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        handler=_agent_update,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="agent_start",
        description="[Dev Tier 2] Start an agent.",
        required_scope="agents:control",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"agent_id": {"type": "string", "minLength": 1, "maxLength": 128}},
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        handler=_agent_start,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="agent_stop",
        description="[Dev Tier 2] Stop an agent.",
        required_scope="agents:control",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"agent_id": {"type": "string", "minLength": 1, "maxLength": 128}},
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        handler=_agent_stop,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="agent_restart",
        description="[Dev Tier 2] Restart an agent.",
        required_scope="agents:control",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"agent_id": {"type": "string", "minLength": 1, "maxLength": 128}},
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        handler=_agent_restart,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="agent_message_send",
        description="[Dev Tier 2] Start a run by sending a message to an agent.",
        required_scope="runs:execute",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "minLength": 1, "maxLength": 128},
                "message": {"type": "string", "minLength": 1, "maxLength": 16000},
            },
            "required": ["agent_id", "message"],
            "additionalProperties": False,
        },
        handler=_agent_message_send,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="run_tests",
        description="[Dev Tier 2] Run backend pytest inside the project.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"target": {"type": "string", "maxLength": 400}},
            "additionalProperties": False,
        },
        handler=_run_tests,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="run_lint",
        description="[Dev Tier 2] Run ruff check on backend/app and backend/tests.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_run_lint,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="git_status",
        description="[Dev Tier 2] Show short git status and branch.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_git_status,
        read_only=True,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="git_diff",
        description="[Dev Tier 2] Show git diff for the repo or one path.",
        required_scope="dev:read",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string", "maxLength": 400}},
            "additionalProperties": False,
        },
        handler=_git_diff,
        read_only=True,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="git_commit",
        description="[Dev Tier 2] Commit staged changes on branch ai-dev.",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"message": {"type": "string", "minLength": 3, "maxLength": 200}},
            "required": ["message"],
            "additionalProperties": False,
        },
        handler=_git_commit,
        read_only=False,
        destructive_hint=False,
        tier=2,
    ),
    McpToolSpec(
        name="git_revert",
        description="[Dev Tier 2] Revert a commit on branch ai-dev.",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {"ref": {"type": "string", "minLength": 1, "maxLength": 80}},
            "additionalProperties": False,
        },
        handler=_git_revert,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="service_restart",
        description="[Dev Tier 2] Restart service, check health, roll back on failure.",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_service_restart,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
    McpToolSpec(
        name="command_run",
        description="[Dev Tier 2] Run an allowlisted program with argv (never shell=True).",
        required_scope="dev:write",
        min_role=UserRole.ADMIN,
        input_schema={
            "type": "object",
            "properties": {
                "program": {"type": "string", "enum": sorted(COMMAND_ALLOWLIST)},
                "args": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 32,
                },
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 120},
            },
            "required": ["program"],
            "additionalProperties": False,
        },
        handler=_command_run,
        read_only=False,
        destructive_hint=True,
        tier=2,
    ),
)

DEV_TOOL_MAP: dict[str, McpToolSpec] = {spec.name: spec for spec in DEV_TOOL_SPECS}
