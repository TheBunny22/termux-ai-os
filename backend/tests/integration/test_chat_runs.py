"""Integration tests for upgraded run lifecycle, event sequencing, retry, and recovery."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app
from app.providers.base import StreamChunk, TokenUsage, ToolCallRequest
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN, mark_started


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        host="127.0.0.1",
        port=8000,
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-unit-tests-only",
    )


async def _setup_admin(c: AsyncClient) -> str:
    s = await c.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert s.status_code == 201
    login = await c.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return str(login.json()["csrf_token"])


async def _create_provider_and_agent(
    c: AsyncClient, headers: dict[str, str], params: dict[str, Any] | None = None
) -> tuple[str, str]:
    prov = await c.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "mock-openai",
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o-mini",
        },
    )
    assert prov.status_code == 201
    pid = str(prov.json()["id"])
    sec = await c.put(
        f"/api/v1/providers/{pid}/secret",
        headers=headers,
        json={"api_key": "sk-test-fake-key-123456"},
    )
    assert sec.status_code == 200
    agent = await c.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": "chat-agent",
            "name": "Chat Agent",
            "provider_id": pid,
            "model": "gpt-4o-mini",
            "parameters": params or {"temperature": 0.2, "max_tokens": 512, "max_tool_steps": 4},
        },
    )
    assert agent.status_code == 201
    agent_id = str(agent.json()["id"])
    mark_started(c._transport.app, agent_id)  # type: ignore[attr-defined]
    return pid, agent_id


async def test_run_sequenced_events_activity_persistence_and_retry(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))

    async def fake_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="text_delta", delta="Hello ")
        yield StreamChunk(type="text_delta", delta="**world**")
        yield StreamChunk(
            type="usage",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )
        yield StreamChunk(type="done")

    app.state.provider_service.stream_with_provider = fake_stream  # type: ignore[method-assign]
    sub = app.state.event_bus.create_subscription()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        csrf = await _setup_admin(c)
        headers = {"X-CSRF-Token": csrf}
        _pid, aid = await _create_provider_and_agent(c, headers)
        app.state.event_bus.subscribe(sub, [f"agent:{aid}"])

        created = await c.post(
            f"/api/v1/agents/{aid}/runs",
            headers=headers,
            json={"input_text": "Say hello"},
        )
        assert created.status_code == 202
        rid = str(created.json()["id"])

        for _ in range(40):
            await asyncio.sleep(0.02)
            cur = await c.get(f"/api/v1/agents/{aid}/runs/{rid}")
            if cur.json()["status"] == "completed":
                break
        assert cur.json()["status"] == "completed"
        assert cur.json()["output_text"] == "Hello **world**"
        assert cur.json()["total_tokens"] == 15

        # Collect emitted WS events and confirm monotonic sequence & version=1
        events = []
        while not sub.queue.empty():
            events.append(sub.queue.get_nowait().to_envelope())
        assert events[0]["version"] == 1
        seqs = [e["sequence"] for e in events if e.get("sequence") is not None]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
        types = [e["type"] for e in events]
        assert "run.queued" in types
        assert "run.started" in types
        assert "run.status" in types
        assert "run.token" in types
        assert "run.completed" in types

        # Persisted activity logs filterable by run_id (no token spam)
        logs = await c.get(f"/api/v1/agents/{aid}/logs?category=run&run_id={rid}")
        assert logs.status_code == 200
        sources = {row["source"] for row in logs.json()}
        assert "run.queued" in sources
        assert "run.completed" in sources
        assert "run.token" not in sources

        # Retry endpoint creates a fresh queued run with the same prompt
        retried = await c.post(f"/api/v1/agents/{aid}/runs/{rid}/retry", headers=headers)
        assert retried.status_code == 202
        assert retried.json()["id"] != rid
        assert retried.json()["input_text"] == "Say hello"

        # Wait for retry run to finish cleanly before exit
        for _ in range(40):
            await asyncio.sleep(0.02)
            r2 = await c.get(f"/api/v1/agents/{aid}/runs/{retried.json()['id']}")
            if r2.json()["status"] == "completed":
                break
        assert r2.json()["status"] == "completed"


async def test_run_terminal_state_guard_and_orphan_reconciliation(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        csrf = await _setup_admin(c)
        headers = {"X-CSRF-Token": csrf}
        _pid, aid = await _create_provider_and_agent(c, headers)

        # Insert a stale queued row directly via repository to simulate abrupt SIGKILL
        stale_id = "stale-run-0001"
        app.state.run_service._runs.create_run(
            run_id=stale_id,
            agent_id=aid,
            initiated_by=None,
            input_text="orphaned prompt",
            provider_type="openai",
            model="gpt-4o-mini",
        )
        assert app.state.run_service.reconcile_orphaned_runs() == 1
        row = await c.get(f"/api/v1/agents/{aid}/runs/{stale_id}")
        assert row.json()["status"] == "failed"
        assert row.json()["error_code"] == "CONTROL_PLANE_RESTART"

        # Attempt to overwrite terminal status must return False and preserve 'failed'
        overwrote = app.state.run_service._runs.complete_run(
            stale_id,
            status="completed",
            output_text="late overwrite",
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            latency_ms=10,
        )
        assert overwrote is False
        row_after = await c.get(f"/api/v1/agents/{aid}/runs/{stale_id}")
        assert row_after.json()["status"] == "failed"
        assert row_after.json()["output_text"] is None


async def test_run_automatic_tool_calling_loop_enforces_permissions(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    step_calls = 0

    async def fake_tool_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        nonlocal step_calls
        step_calls += 1
        tools = kw.get("tools") or []
        if step_calls == 1:
            assert any(t.name == "time.now" for t in tools)
            assert not any(t.name == "workspace.write_file" for t in tools)
            yield StreamChunk(
                type="tool_call",
                tool_call=ToolCallRequest(id="tc-1", name="time.now", arguments={}),
            )
            yield StreamChunk(
                type="usage",
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )
            yield StreamChunk(
                type="usage",
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )
            yield StreamChunk(type="done", finish_reason="tool_calls")
        else:
            msgs = kw.get("messages") or []
            assert any(m.role == "tool" and m.tool_name == "time.now" for m in msgs)
            yield StreamChunk(type="text_delta", delta="Current UTC time checked.")
            yield StreamChunk(
                type="usage",
                usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
            )
            yield StreamChunk(type="done", finish_reason="stop")

    app.state.provider_service.stream_with_provider = fake_tool_stream  # type: ignore[method-assign]
    sub = app.state.event_bus.create_subscription()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        csrf = await _setup_admin(c)
        headers = {"X-CSRF-Token": csrf}
        _pid, aid = await _create_provider_and_agent(c, headers)
        # Grant ONLY time.now (not workspace.write_file)
        perm = await c.put(
            f"/api/v1/agents/{aid}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "tool",
                    "resource_id": "time.now",
                    "action": "invoke",
                    "allowed": True,
                }
            ],
        )
        assert perm.status_code == 200
        app.state.event_bus.subscribe(sub, [f"agent:{aid}"])

        created = await c.post(
            f"/api/v1/agents/{aid}/runs",
            headers=headers,
            json={"input_text": "What time is it?"},
        )
        assert created.status_code == 202
        rid = str(created.json()["id"])

        for _ in range(40):
            await asyncio.sleep(0.02)
            cur = await c.get(f"/api/v1/agents/{aid}/runs/{rid}")
            if cur.json()["status"] in ("completed", "failed"):
                break
        assert cur.json()["status"] == "completed"
        assert cur.json()["output_text"] == "Current UTC time checked."
        assert cur.json()["total_tokens"] == 45
        assert step_calls == 2

        types = []
        while not sub.queue.empty():
            types.append(sub.queue.get_nowait().to_envelope()["type"])
        assert "run.tool_call" in types
        assert "run.tool_result" in types

        msgs = await c.get(f"/api/v1/agents/{aid}/messages")
        assert any(m["role"] == "tool" and m["tool_name"] == "time.now" for m in msgs.json())


async def test_run_tool_loop_breaker_and_graceful_budget_synthesis(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    step = 0

    async def looping_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        nonlocal step
        step += 1
        tools = kw.get("tools")
        if step <= 3:
            # Repeated identical calls -> 3rd should be blocked by TOOL_LOOP_DETECTED
            assert tools is not None
            yield StreamChunk(
                type="tool_call",
                tool_call=ToolCallRequest(id=f"tc-{step}", name="time.now", arguments={}),
            )
            yield StreamChunk(type="done", finish_reason="tool_calls")
        else:
            # Step 4 is the final budget-exhaustion pass with tools=None
            assert tools is None
            msgs = kw.get("messages") or []
            assert any("TOOL_LOOP_DETECTED" in m.content for m in msgs if m.role == "tool")
            yield StreamChunk(type="text_delta", delta="Summary from collected results.")
            yield StreamChunk(type="done", finish_reason="stop")

    app.state.provider_service.stream_with_provider = looping_stream  # type: ignore[method-assign]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        csrf = await _setup_admin(c)
        headers = {"X-CSRF-Token": csrf}
        _pid, aid = await _create_provider_and_agent(
            c, headers, params={"temperature": 0.2, "max_tokens": 512, "max_tool_steps": 3}
        )
        perm = await c.put(
            f"/api/v1/agents/{aid}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "tool",
                    "resource_id": "time.now",
                    "action": "invoke",
                    "allowed": True,
                }
            ],
        )
        assert perm.status_code == 200

        created = await c.post(
            f"/api/v1/agents/{aid}/runs",
            headers=headers,
            json={"input_text": "Check time repeatedly"},
        )
        assert created.status_code == 202
        rid = str(created.json()["id"])

        for _ in range(40):
            await asyncio.sleep(0.02)
            cur = await c.get(f"/api/v1/agents/{aid}/runs/{rid}")
            if cur.json()["status"] in ("completed", "failed"):
                break

        assert cur.json()["status"] == "completed"
        assert cur.json()["output_text"] == "Summary from collected results."
        msgs = await c.get(f"/api/v1/agents/{aid}/messages")
        tool_msgs = [m for m in msgs.json() if m["role"] == "tool"]
        assert len(tool_msgs) == 3
        assert tool_msgs[2]["metadata"]["status"] == "skipped"
        assistant_msgs = [m for m in msgs.json() if m["role"] == "assistant"]
        assert assistant_msgs[-1]["metadata"]["tool_step_limit_reached"] is True
