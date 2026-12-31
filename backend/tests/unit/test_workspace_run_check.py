"""Unit tests for the allowlisted workspace.run_check tool."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.domain.errors import AppError
from app.tools.base import ToolExecutionContext
from app.tools.builtins import workspace


def _ctx(tmp_path: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        agent_id="agent-test",
        run_id="run-test",
        workspace_dir=tmp_path,
        timeout_sec=45,
        max_output_bytes=32_768,
    )


def _find_handler(name: str = "workspace.run_check") -> Any:
    for definition, handler in workspace.get_builtin_tools():
        if definition.name == name:
            return handler
    raise AssertionError(f"{name} not registered")


@pytest.mark.asyncio
async def test_rejects_disallowed_check(tmp_path: Path) -> None:
    handler = _find_handler()
    with pytest.raises(AppError, match="allowlist"):
        await handler({"check": "bash"}, _ctx(tmp_path))


@pytest.mark.asyncio
async def test_rejects_flag_injection_and_traversal(tmp_path: Path) -> None:
    handler = _find_handler()
    with pytest.raises(AppError, match="must not start with '-'"):
        await handler({"check": "python_compile", "target": "-c"}, _ctx(tmp_path))
    with pytest.raises(AppError, match="escapes"):
        await handler({"check": "python_compile", "target": "../../etc/passwd"}, _ctx(tmp_path))


@pytest.mark.asyncio
async def test_rejects_target_for_git_checks(tmp_path: Path) -> None:
    handler = _find_handler()
    with pytest.raises(ValueError, match="does not accept a target"):
        await handler({"check": "git_status", "target": "file.py"}, _ctx(tmp_path))


@pytest.mark.asyncio
async def test_runs_python_compile_inside_workspace(tmp_path: Path) -> None:
    sample = tmp_path / "ok.py"
    sample.write_text("x = 1 + 2\n", encoding="utf-8")
    handler = _find_handler()
    res = await handler({"check": "python_compile", "target": "ok.py"}, _ctx(tmp_path))
    assert res["exit_code"] == 0
    assert res["check"] == "python_compile"
    assert res["truncated"] is False


@pytest.mark.asyncio
async def test_caps_output_and_strips_secret_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-never-leak")
    big_output = b"A" * (workspace.MAX_CHECK_OUTPUT_BYTES + 500)
    captured_env: dict[str, str] = {}

    class FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return (big_output, b"")

        def kill(self) -> None:
            pass

        async def wait(self) -> int:
            return 0

    async def fake_exec(*_args: Any, **kwargs: Any) -> FakeProc:
        captured_env.update(kwargs["env"])
        return FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    handler = _find_handler()
    res = await handler({"check": "git_status"}, _ctx(tmp_path))
    assert res["truncated"] is True
    assert len(res["output"]) == workspace.MAX_CHECK_OUTPUT_BYTES
    assert "OPENAI_API_KEY" not in captured_env


@pytest.mark.asyncio
async def test_node_checks_and_repo_scope_guards(tmp_path: Path) -> None:
    for name in ("tsc", "eslint", "vitest"):
        assert name in workspace.CHECK_COMMANDS
        assert workspace.CHECK_COMMANDS[name][0] == "node"
    handler = _find_handler()
    with pytest.raises(ValueError, match="scope must be"):
        await handler({"check": "git_status", "scope": "system"}, _ctx(tmp_path))
    with pytest.raises(AppError, match="escapes"):
        await handler(
            {"check": "python_compile", "scope": "repo", "target": "../../etc/passwd"},
            _ctx(tmp_path),
        )


@pytest.mark.asyncio
async def test_read_lines_and_secret_scan(tmp_path: Path) -> None:
    f = tmp_path / "sample.py"
    f.write_text("\n".join(f"line_{i}" for i in range(1, 11)), encoding="utf-8")
    read_lines = _find_handler("workspace.read_lines")
    res = await read_lines({"path": "sample.py", "start_line": 3, "end_line": 5}, _ctx(tmp_path))
    assert res["content"] == "3: line_3\n4: line_4\n5: line_5"
    assert res["total_lines"] == 10

    secret = "sk-" + "a1b2c3d4e5f6g7h8i9j0k1l2"
    (tmp_path / "leak.txt").write_text(f"KEY={secret}\n", encoding="utf-8")
    scan = _find_handler("security.secret_scan")
    findings = await scan({}, _ctx(tmp_path))
    assert findings == [{"file": "leak.txt", "line": 1, "rule": "openai_key"}]
    assert secret not in str(findings)


@pytest.mark.asyncio
async def test_apply_patch_requires_unique_match(tmp_path: Path) -> None:
    f = tmp_path / "code.py"
    f.write_text("a = 1\nb = 2\n", encoding="utf-8")
    patch = _find_handler("workspace.apply_patch")
    res = await patch(
        {"path": "code.py", "target": "b = 2", "replacement": "b = 42"}, _ctx(tmp_path)
    )
    assert res["patched"] == "code.py"
    assert f.read_text(encoding="utf-8") == "a = 1\nb = 42\n"

    with pytest.raises(ValueError, match="not found"):
        await patch({"path": "code.py", "target": "missing", "replacement": "x"}, _ctx(tmp_path))

    f.write_text("dup\ndup\n", encoding="utf-8")
    with pytest.raises(ValueError, match="matched 2 times"):
        await patch({"path": "code.py", "target": "dup", "replacement": "one"}, _ctx(tmp_path))

    with pytest.raises(AppError, match="escapes"):
        await patch(
            {"path": "../../etc/hosts", "target": "a", "replacement": "b"}, _ctx(tmp_path)
        )


@pytest.mark.asyncio
async def test_repo_scope_backend_cwd_for_pytest_and_mypy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_cwds: list[str] = []

    class FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return (b"ok", b"")

        def kill(self) -> None:
            pass

        async def wait(self) -> int:
            return 0

    async def fake_exec(*_args: Any, **kwargs: Any) -> FakeProc:
        seen_cwds.append(kwargs["cwd"])
        return FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    handler = _find_handler()
    await handler({"check": "pytest", "scope": "repo"}, _ctx(tmp_path))
    await handler({"check": "mypy", "scope": "repo"}, _ctx(tmp_path))
    expected = str((workspace._REPO_ROOT / "backend").resolve())
    assert seen_cwds == [expected, expected]
