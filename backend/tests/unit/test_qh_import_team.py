"""Unit tests for scripts/quantumhare/import_team.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "quantumhare" / "import_team.py"
SPEC = importlib.util.spec_from_file_location("import_team", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def _write_bp(directory: Path, stem: str) -> None:
    (directory / f"{stem}.json").write_text(
        json.dumps({"format": "termux-ai-os/agent", "version": 1, "name": stem}),
        encoding="utf-8",
    )


def test_allowed_base_urls() -> None:
    assert mod.is_allowed_base_url("http://127.0.0.1:8000")
    assert mod.is_allowed_base_url("http://localhost:8000")
    assert mod.is_allowed_base_url("http://192.168.1.42:8000")
    assert not mod.is_allowed_base_url("https://example.com")
    assert not mod.is_allowed_base_url("ftp://127.0.0.1:8000")


def test_orders_specialists_before_orchestrator(tmp_path: Path) -> None:
    _write_bp(tmp_path, "qh-orchestrator")
    _write_bp(tmp_path, "qh-quality-platform")
    _write_bp(tmp_path, "qh-business-solutions")

    stems = [p.stem for p in mod.ordered_blueprints(tmp_path)]
    assert stems == ["qh-business-solutions", "qh-quality-platform", "qh-orchestrator"]


def test_skips_existing_and_allows_pending_skill_warnings(tmp_path: Path) -> None:
    _write_bp(tmp_path, "qh-alpha")
    _write_bp(tmp_path, "qh-orchestrator")
    calls: list[tuple[str, str, Any]] = []

    def fake_req(method: str, url: str, token: str, body: Any = None) -> Any:
        calls.append((method, url, body))
        if method == "GET":
            return [{"slug": "qh-alpha", "id": "id-1"}]
        return {"warnings": ["Skill 'tdd' is pending approval"]}

    rc = mod.import_team(
        "http://127.0.0.1:8000",
        "prov-1",
        "tok",
        model="nvidia/test",
        blueprints_dir=tmp_path,
        request_fn=fake_req,
    )
    assert rc == 0
    assert [c[0] for c in calls] == ["GET", "POST"]
    assert calls[1][2]["slug"] == "qh-orchestrator"
    assert calls[1][2]["blueprint"]["model"] == "nvidia/test"


def test_update_adds_tools_and_tokens_without_deleting(tmp_path: Path) -> None:
    blueprint = {
        "name": "qh-alpha",
        "tools": ["agent_delegate", "memory_search", "web_search"],
        "parameters": {"max_tokens": 4096},
    }
    (tmp_path / "qh-alpha.json").write_text(json.dumps(blueprint), encoding="utf-8")
    params = {"temperature": 0.7, "max_tokens": 1024, "max_tool_steps": None}
    grant = {"scope_type": "tool", "action": "invoke"}
    current = [
        {**grant, "id": "p1", "resource_id": "memory_search", "allowed": True},
        {**grant, "id": "p2", "resource_id": "web_search", "allowed": False},
    ]
    calls: list[tuple[str, str, Any]] = []

    def fake_req(method: str, url: str, _credential: str, body: Any = None) -> Any:
        calls.append((method, url, body))
        if url.endswith("/agents"):
            return [{"slug": "qh-alpha", "id": "id-1", "parameters": params}]
        return current if method == "GET" else None

    rc = mod.import_team(
        "http://127.0.0.1:8000",
        "prov-1",
        "tok",
        blueprints_dir=tmp_path,
        update=True,
        request_fn=fake_req,
    )

    assert rc == 0
    assert [c[0] for c in calls] == ["GET", "GET", "PUT", "PATCH"]
    allowed = {p["resource_id"]: p["allowed"] for p in calls[2][2]}
    # A tool that the owner switched off stays off.
    assert allowed == {"memory_search": True, "web_search": False, "agent_delegate": True}
    assert calls[3][2] == {"parameters": {**params, "max_tokens": 4096}}


def test_exits_nonzero_on_unexpected_warning(tmp_path: Path) -> None:
    _write_bp(tmp_path, "qh-orchestrator")

    def fake_req(method: str, url: str, token: str, body: Any = None) -> Any:
        return [] if method == "GET" else {"warnings": ["Tool 'web_search' is missing"]}

    rc = mod.import_team(
        "http://127.0.0.1:8000", "prov-1", "tok", blueprints_dir=tmp_path, request_fn=fake_req
    )
    assert rc == 1
