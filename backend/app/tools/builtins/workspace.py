"""Safe workspace-confined built-in tools (no shell, strict path_guard)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import policy_denied
from app.security.path_guard import resolve_within_root
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler

MAX_FILE_BYTES = 1_048_576  # 1 MiB cap per read/write
MAX_CHECK_OUTPUT_BYTES = 16_384  # 16 KiB stdout/stderr cap
MAX_READ_LINES = 400
CHECK_TIMEOUT_SEC = 40
_SAFE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
_REPO_ROOT = Path(__file__).resolve().parents[4]
CHECK_COMMANDS: dict[str, tuple[str, ...]] = {
    "git_status": ("git", "status", "--short"),
    "git_diff_stat": ("git", "diff", "--stat"),
    "pytest": (sys.executable, "-m", "pytest", "-q"),
    "ruff_check": ("ruff", "check"),
    "mypy": (sys.executable, "-m", "mypy"),
    "python_compile": (sys.executable, "-m", "py_compile"),
    # Invoke node directly because Termux has no /usr/bin/env shim.
    "tsc": ("node", "node_modules/typescript/bin/tsc", "--noEmit"),
    "eslint": ("node", "node_modules/eslint/bin/eslint.js", "--max-warnings=0"),
    "vitest": ("node", "node_modules/vitest/vitest.mjs", "run"),
}
_NO_TARGET_CHECKS = frozenset({"git_status", "git_diff_stat"})
_NODE_CHECKS = frozenset({"tsc", "eslint", "vitest"})
_BACKEND_CHECKS = frozenset({"pytest", "mypy"})
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


async def _time_now(_args: dict[str, Any], _ctx: ToolExecutionContext) -> str:
    return datetime.now(UTC).isoformat()


async def _list_files(args: dict[str, Any], ctx: ToolExecutionContext) -> list[str]:
    subpath = str(args.get("path", ".")).strip() or "."
    target = resolve_within_root(ctx.workspace_dir, subpath)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.exists() or not target.is_dir():
        return []
    entries = sorted(str(p.relative_to(ctx.workspace_dir.resolve())) for p in target.iterdir())
    return entries[:200]


async def _read_file(args: dict[str, Any], ctx: ToolExecutionContext) -> str:
    rel_path = str(args.get("path", ""))
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.is_file():
        raise FileNotFoundError(f"File '{rel_path}' does not exist in workspace.")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("File exceeds maximum allowed read size (1 MiB).")
    return target.read_text(encoding="utf-8", errors="replace")


async def _write_file(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    rel_path = str(args.get("path", ""))
    content = str(args.get("content", ""))
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_FILE_BYTES:
        raise ValueError("Content exceeds maximum allowed write size (1 MiB).")
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encoded)
    return {"written": rel_path, "bytes": len(encoded)}


async def _search_text(args: dict[str, Any], ctx: ToolExecutionContext) -> list[dict[str, Any]]:
    needle = str(args.get("query", "")).lower()
    if not needle:
        return []
    matches: list[dict[str, Any]] = []
    root = ctx.workspace_dir.resolve()
    if not root.exists():
        return []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            continue
        rel = path.relative_to(root)
        safe_path = resolve_within_root(ctx.workspace_dir, rel.as_posix())
        if safe_path is None or not safe_path.is_file():
            continue
        if safe_path.stat().st_size > MAX_FILE_BYTES:
            continue
        try:
            text = safe_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                matches.append(
                    {
                        "file": str(rel),
                        "line": idx,
                        "snippet": line[:200],
                    }
                )
                if len(matches) >= 50:
                    return matches
    return matches


async def _read_lines(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    rel_path = str(args.get("path", ""))
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.is_file():
        raise FileNotFoundError(f"File '{rel_path}' does not exist in workspace.")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("File exceeds maximum allowed read size (1 MiB).")
    start = max(1, int(args.get("start_line", 1)))
    end = int(args.get("end_line", start + 199))
    if end < start:
        raise ValueError("end_line must be greater than or equal to start_line.")
    end = min(end, start + MAX_READ_LINES - 1)
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    selected = [f"{i}: {lines[i - 1]}" for i in range(start, min(end, len(lines)) + 1)]
    return {
        "path": rel_path,
        "start_line": start,
        "end_line": min(end, len(lines)),
        "total_lines": len(lines),
        "content": "\n".join(selected),
    }


async def _secret_scan(_args: dict[str, Any], ctx: ToolExecutionContext) -> list[dict[str, Any]]:
    """Report file, line, and rule name only — never return matched secret values."""
    findings: list[dict[str, Any]] = []
    root = ctx.workspace_dir.resolve()
    if not root.exists():
        return findings
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            continue
        rel = path.relative_to(root)
        safe_path = resolve_within_root(ctx.workspace_dir, rel.as_posix())
        if safe_path is None or not safe_path.is_file():
            continue
        if safe_path.stat().st_size > MAX_FILE_BYTES:
            continue
        try:
            text = safe_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            for rule, pattern in _SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append({"file": rel.as_posix(), "line": idx, "rule": rule})
                    if len(findings) >= 100:
                        return findings
    return findings


async def _apply_patch(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    """Replace one exact, unique text match inside a workspace file."""
    rel_path = str(args.get("path", ""))
    target_text = str(args.get("target", ""))
    replacement = str(args.get("replacement", ""))
    if not target_text:
        raise ValueError("target must not be empty.")
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.is_file():
        raise FileNotFoundError(f"File '{rel_path}' does not exist in workspace.")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("File exceeds maximum allowed size (1 MiB).")
    content = target.read_text(encoding="utf-8", errors="replace")
    count = content.count(target_text)
    if count == 0:
        raise ValueError("target text was not found in file.")
    if count > 1:
        raise ValueError(f"target text matched {count} times; provide more surrounding context.")
    updated = content.replace(target_text, replacement, 1)
    encoded = updated.encode("utf-8")
    if len(encoded) > MAX_FILE_BYTES:
        raise ValueError("Patched file exceeds maximum allowed size (1 MiB).")
    target.write_bytes(encoded)
    return {"patched": rel_path, "bytes": len(encoded)}


async def _run_check(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    check = str(args.get("check", "")).strip()
    base_cmd = CHECK_COMMANDS.get(check)
    if base_cmd is None:
        raise policy_denied(f"Check '{check}' is not in the allowlist.")

    scope = str(args.get("scope", "workspace")).strip() or "workspace"
    if scope not in {"workspace", "repo"}:
        raise ValueError("scope must be 'workspace' or 'repo'.")

    if scope == "repo":
        # Node checks live under frontend/; pytest/mypy config lives under backend/.
        if check in _NODE_CHECKS:
            base_root = _REPO_ROOT / "frontend"
        elif check in _BACKEND_CHECKS:
            base_root = _REPO_ROOT / "backend"
        else:
            base_root = _REPO_ROOT
        root = base_root.resolve()
    else:
        root = ctx.workspace_dir.resolve()

    argv = list(base_cmd)
    raw_target = str(args.get("target", "")).strip()
    if raw_target:
        if check in _NO_TARGET_CHECKS:
            raise ValueError(f"Check '{check}' does not accept a target path.")
        if raw_target.startswith("-"):
            raise policy_denied("Target path must not start with '-'.")
        resolved = resolve_within_root(root, raw_target)
        if resolved is None:
            raise policy_denied("Path escapes the allowed check directory.")
        argv.append(resolved.relative_to(root).as_posix())

    if scope == "workspace":
        root.mkdir(parents=True, exist_ok=True)
    # Strip provider keys and .env secrets from the subprocess environment.
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONUNBUFFERED"] = "1"

    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(root),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return {
            "check": check,
            "scope": scope,
            "exit_code": None,
            "output": f"Command '{argv[0]}' not installed.",
            "truncated": False,
        }

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=CHECK_TIMEOUT_SEC)
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        raise

    combined = (stdout + (b"\n" + stderr if stderr else b"")).strip()
    truncated = len(combined) > MAX_CHECK_OUTPUT_BYTES
    text = combined[:MAX_CHECK_OUTPUT_BYTES].decode("utf-8", errors="replace")
    return {
        "check": check,
        "scope": scope,
        "exit_code": proc.returncode,
        "output": text,
        "truncated": truncated,
    }


def get_builtin_tools() -> list[tuple[ToolDefinition, ToolHandler]]:
    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="time.now",
                description="Return current UTC ISO-8601 timestamp.",
                input_schema={"type": "object", "properties": {}},
                permission_scope="time:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=5,
            ),
            _time_now,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.list_files",
                description="List files inside the agent's isolated workspace directory.",
                input_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            _list_files,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.read_file",
                description="Read a UTF-8 text file strictly inside the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["path"],
                    "properties": {"path": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            _read_file,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.write_file",
                description="Write a UTF-8 text file strictly inside the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["path", "content"],
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
                permission_scope="workspace:write",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=10,
            ),
            _write_file,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.search_text",
                description="Search text inside files within the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {"query": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=15,
            ),
            _search_text,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.read_lines",
                description=(
                    "Read a line range (up to 400 lines) from a UTF-8 file inside the agent's "
                    "workspace to save context tokens."
                ),
                input_schema={
                    "type": "object",
                    "required": ["path"],
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            _read_lines,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="security.secret_scan",
                description=(
                    "Scan workspace files for common leaked credentials. Reports file, line, "
                    "and rule name only (never secret values)."
                ),
                input_schema={"type": "object", "properties": {}},
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=15,
            ),
            _secret_scan,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.apply_patch",
                description=(
                    "Replace one exact, unique text block in a UTF-8 file inside the agent's "
                    "workspace. Safer and smaller than rewriting whole files."
                ),
                input_schema={
                    "type": "object",
                    "required": ["path", "target", "replacement"],
                    "properties": {
                        "path": {"type": "string"},
                        "target": {"type": "string"},
                        "replacement": {"type": "string"},
                    },
                },
                permission_scope="workspace:write",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=10,
            ),
            _apply_patch,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.run_check",
                description=(
                    "Run an allowlisted verification check (git_status, git_diff_stat, "
                    "pytest, ruff_check, mypy, python_compile, tsc, eslint, vitest) in the "
                    "agent's workspace or read-only against the repo (scope='repo'). "
                    "No arbitrary shell commands."
                ),
                input_schema={
                    "type": "object",
                    "required": ["check"],
                    "properties": {
                        "check": {"type": "string", "enum": sorted(CHECK_COMMANDS)},
                        "scope": {"type": "string", "enum": ["workspace", "repo"]},
                        "target": {"type": "string"},
                    },
                },
                permission_scope="workspace:check",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=CHECK_TIMEOUT_SEC + 5,
            ),
            _run_check,
        ),
    ]
