"""Templates, copy, export and import, workspace files, and schedules."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.domain.errors import AppError
from app.main import create_app
from app.providers.base import StreamChunk
from app.services.schedule_service import _iso, next_run
from tests.integration.test_agent_settings import _save
from tests.integration.test_plugins_mcp import _bootstrap_admin, _make_settings, _write_calc_plugin
from tests.integration.test_run_reliability import _console, _wait


async def _answer(**_kw: Any) -> AsyncIterator[StreamChunk]:
    yield StreamChunk(type="text_delta", delta="done")


async def _grant(c: Any, agent_id: str, *names: str) -> None:
    rows = [
        {"scope_type": "tool", "resource_id": n, "action": "invoke", "allowed": True} for n in names
    ]
    assert (await c.put(f"/api/v1/agents/{agent_id}/permissions", json=rows)).status_code == 200


# ── Templates, export, import ───────────────────────────────────────────────


async def test_every_builtin_template_creates_an_agent_with_its_tools(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, aid):
        provider_id = (await c.get(f"/api/v1/agents/{aid}")).json()["provider_id"]
        templates = (await c.get("/api/v1/agent-templates")).json()
        assert len(templates) == 7
        for i, template in enumerate(templates):
            blueprint = template["blueprint"] | {"model": "m"}
            made = await c.post(
                "/api/v1/agents/import",
                json={"slug": f"agent-{i}", "provider_id": provider_id, "blueprint": blueprint},
            )
            assert made.status_code == 201, made.text
            assert made.json()["warnings"] == []  # every named tool really exists
            agent_id = made.json()["agent"]["id"]
            grants = (await c.get(f"/api/v1/agents/{agent_id}/permissions")).json()
            assert {g["resource_id"] for g in grants} == set(blueprint["tools"])
            assert "delete" not in str(grants)
            saved = (await c.get(f"/api/v1/agents/{agent_id}/intelligence")).json()["config"]
            assert saved == blueprint["intelligence"]
        assert (await c.delete("/api/v1/agent-templates/builtin-coding")).status_code == 409


async def test_export_and_import_make_an_identical_agent(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, aid):
        await _grant(c, aid, "time.now", "workspace.read_file")
        await _save(c, aid, loop={"ask_before": "medium", "timeout_sec": 77}, memory={"types": []})
        await c.patch(
            f"/api/v1/agents/{aid}", json={"restart_policy": "never", "system_prompt": "Be kind."}
        )
        exported = (await c.get(f"/api/v1/agents/{aid}/export")).json()
        copy = await c.post("/api/v1/agents/import", json={"slug": "copy", "blueprint": exported})
        assert copy.status_code == 201, copy.text
        again = (await c.get(f"/api/v1/agents/{copy.json()['agent']['id']}/export")).json()
        assert again == exported
        assert (exported["system_prompt"], exported["restart_policy"]) == ("Be kind.", "never")
        assert copy.json()["agent"]["desired_state"] == "stopped"
        assert "secret" not in str(exported).lower()

        own = await c.post(
            "/api/v1/agent-templates", json={"name": "My setup", "blueprint": exported}
        )
        assert own.status_code == 201
        same = await c.post(
            "/api/v1/agent-templates", json={"name": "My setup", "blueprint": exported}
        )
        assert same.status_code == 409
        assert (await c.get("/api/v1/agent-templates")).json()[0]["blueprint"]["name"] == "My setup"
        url = f"/api/v1/agent-templates/{own.json()['id']}"
        assert (await c.delete(url)).status_code == 204
        assert (await c.delete(url)).status_code == 404


async def test_import_names_what_is_missing_and_refuses_bad_files(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, _aid):
        blueprint: dict[str, Any] = {
            "name": "From a friend",
            "model": "m",
            "provider": "Not here",
            "tools": ["time.now", "plugin.gone"],
            "skills": ["unknown-skill"],
        }
        made = await c.post("/api/v1/agents/import", json={"slug": "a1", "blueprint": blueprint})
        assert made.status_code == 201
        warnings = " ".join(made.json()["warnings"])
        assert all(name in warnings for name in ("Not here", "plugin.gone", "unknown-skill"))

        for change in ({"format": "other"}, {"version": 2}, {"name": ""}, {"model": ""}):
            bad = await c.post(
                "/api/v1/agents/import", json={"slug": "a2", "blueprint": blueprint | change}
            )
            assert bad.status_code == 422, change
        taken = await c.post("/api/v1/agents/import", json={"slug": "a1", "blueprint": blueprint})
        assert taken.status_code == 409


async def test_a_failed_import_leaves_no_half_made_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _console(tmp_path) as (app, c, _aid):

        def fail(*_a: Any, **_k: Any) -> None:
            raise AppError("RUNTIME_ERROR", "disk full", status_code=503)

        monkeypatch.setattr(app.state.agent_core_service, "update_intelligence", fail)
        body = {"slug": "half", "blueprint": {"name": "Half", "model": "m", "tools": ["time.now"]}}
        assert (await c.post("/api/v1/agents/import", json=body)).status_code == 503
        assert "half" not in [a["slug"] for a in (await c.get("/api/v1/agents")).json()]


def test_a_plugin_tool_brings_its_plugin(tmp_path: Path) -> None:
    """Regression: agents made with a plugin tool were refused when they used it."""
    settings = _make_settings(tmp_path)
    _write_calc_plugin(settings.plugins_dir)
    with TestClient(create_app(settings)) as client:
        headers = _bootstrap_admin(client)
        plugin = client.post("/api/v1/plugins/discover", headers=headers).json()[0]
        client.post(f"/api/v1/plugins/{plugin['id']}/enable", headers=headers)
        tools = client.get("/api/v1/tools", headers=headers).json()
        name = next(t["name"] for t in tools if t["source_type"] == "plugin")
        body = {"slug": "calc", "blueprint": {"name": "Calc", "model": "m", "tools": [name]}}
        made = client.post("/api/v1/agents/import", json=body, headers=headers)
        assert made.status_code == 201, made.text
        used = client.post(
            f"/api/v1/agents/{made.json()['agent']['id']}/tools/invoke",
            json={"tool_name": name, "arguments": {"a": 2, "b": 3}},
            headers=headers,
        )
        assert used.status_code == 200, used.text


async def test_operator_cannot_grant_tools_through_import(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, _aid):
        app.state.db.execute("UPDATE users SET role = 'operator';")
        body = {"slug": "x1", "blueprint": {"name": "Xy", "model": "m", "tools": ["time.now"]}}
        assert (await c.post("/api/v1/agents/import", json=body)).status_code == 403
        body["blueprint"].pop("tools")  # type: ignore[attr-defined]
        assert (await c.post("/api/v1/agents/import", json=body)).status_code == 201


# ── Files ───────────────────────────────────────────────────────────────────


async def test_upload_list_download_delete(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, aid):
        url = f"/api/v1/agents/{aid}/files"
        content = b"<script>alert(1)</script>"
        for name in ("data/list.html", "a.txt"):
            up = await c.put(f"{url}/content", params={"path": name}, content=content)
            assert up.status_code == 200, up.text
        assert [f["path"] for f in (await c.get(url)).json()] == ["a.txt", "data/list.html"]

        down = await c.get(f"{url}/content", params={"path": "data/list.html"})
        assert down.content == content
        assert down.headers["content-type"] == "application/octet-stream"
        assert down.headers["content-disposition"].startswith("attachment")
        assert down.headers["x-content-type-options"] == "nosniff"

        assert (await c.delete(f"{url}/content", params={"path": "a.txt"})).status_code == 204
        assert (await c.delete(f"{url}/content", params={"path": "a.txt"})).status_code == 404


async def test_files_cannot_leave_the_agents_folder(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        url = f"/api/v1/agents/{aid}/files/content"
        root = app.state.settings.workspaces_dir / aid
        outside = app.state.settings.workspaces_dir / "secret.txt"
        outside.write_text("private")
        absolute = str(outside.resolve())
        for path in ("../secret.txt", "a/../../secret.txt", absolute, ".", "x\x00y"):
            assert (await c.get(url, params={"path": path})).status_code == 422, path
            assert (await c.put(url, params={"path": path}, content=b"x")).status_code == 422, path
            assert (await c.delete(url, params={"path": path})).status_code == 422, path
        assert outside.read_text() == "private"

        try:
            os.symlink(outside, root / "link.txt")
        except OSError:
            pytest.skip("this account may not create symbolic links")
        assert (await c.get(url, params={"path": "link.txt"})).status_code == 422
        assert (await c.get(url.removesuffix("/content"))).json() == []


async def test_upload_limit_also_without_a_declared_size(tmp_path: Path) -> None:
    async def body() -> AsyncIterator[bytes]:
        for _ in range(1100):
            yield b"x" * 1024

    async with _console(tmp_path) as (_app, c, aid):
        url = f"/api/v1/agents/{aid}/files/content"
        big = await c.put(url, params={"path": "big.bin"}, content=body())
        assert big.status_code == 413
        assert (await c.get(url, params={"path": "big.bin"})).status_code == 404


# ── Schedules ───────────────────────────────────────────────────────────────


def _make_due(app: Any) -> None:
    app.state.db.execute(
        "UPDATE agent_schedules SET next_run_at = ? WHERE enabled = 1;",
        (_iso(datetime.now(UTC) - timedelta(days=3)),),
    )


def test_next_time() -> None:
    now = datetime.now(UTC)
    assert next_run(now, 30, None) == now + timedelta(minutes=30)
    noon = datetime(2026, 5, 4, 12, 0).astimezone()
    assert next_run(noon, None, "12:30").strftime("%d %H:%M") == "04 12:30"
    assert next_run(noon, None, "12:00").strftime("%d %H:%M") == "05 12:00"
    assert next_run(noon, None, "08:15").strftime("%d %H:%M") == "05 08:15"


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs a settable time zone")
def test_daily_time_stays_the_same_when_clocks_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    before = datetime(2026, 3, 28, 9, 0).astimezone()
    assert next_run(before, None, "08:00").strftime("%d %H:%M") == "29 08:00"


async def test_a_due_schedule_runs_once_in_its_own_chat(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _answer
        schedules = app.state.schedule_service
        url = f"/api/v1/agents/{aid}/schedules"
        task = {"name": "Morning news", "prompt": "Check the news", "daily_at": "08:00"}
        made = await c.post(url, json=task)
        assert made.status_code == 201, made.text
        assert schedules.start_due() == 0  # not due yet

        chats = []
        for _ in range(2):
            _make_due(app)  # missed for three days: done once, not three times
            assert schedules.start_due() == 1
            assert schedules.start_due() == 0
            state = (await c.get(url)).json()[0]
            assert (await _wait(c, aid, state["last_run_id"]))["status"] == "completed"
            assert state["next_run_at"] > _iso(datetime.now(UTC))
            chats.append(state["conversation_id"])
        assert chats[0] == chats[1]
        listed = (await c.get(f"/api/v1/agents/{aid}/conversations")).json()
        assert "Schedule: Morning news" in [chat["title"] for chat in listed]

        # Deleting that chat does not break the schedule.
        assert (await c.delete(f"/api/v1/agents/{aid}/conversations/{chats[0]}")).status_code == 204
        _make_due(app)
        assert schedules.start_due() == 1
        await asyncio.sleep(0.2)


async def test_problems_and_pausing(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _answer
        schedules = app.state.schedule_service
        url = f"/api/v1/agents/{aid}/schedules"
        task: dict[str, Any] = {"name": "Often", "prompt": "Go", "every_minutes": 5}
        sid = (await c.post(url, json=task)).json()["id"]

        app.state.db.execute("UPDATE agents SET desired_state = 'stopped';")
        _make_due(app)
        assert schedules.start_due() == 0
        state = (await c.get(url)).json()[0]
        assert "first" in state["last_error"]  # says to start the agent
        assert state["next_run_at"] > _iso(datetime.now(UTC))

        paused = await c.put(f"{url}/{sid}", json=task | {"enabled": False})
        assert paused.json()["next_run_at"] is None
        assert paused.json()["last_error"] is None

        for bad in (
            {"every_minutes": 1},
            {"every_minutes": None},
            {"daily_at": "08:00"},
            {"every_minutes": None, "daily_at": "24:00"},
            {"prompt": ""},
        ):
            assert (await c.post(url, json=task | bad)).status_code == 422, bad

        assert (await c.delete(f"{url}/{sid}")).status_code == 204
        assert (await c.put(f"{url}/{sid}", json=task)).status_code == 404

        app.state.db.execute("UPDATE users SET role = 'viewer';")
        assert (await c.get(url)).status_code == 200
        assert (await c.post(url, json=task)).status_code == 403
        up = await c.put(f"/api/v1/agents/{aid}/files/content", params={"path": "a"}, content=b"x")
        assert up.status_code == 403
