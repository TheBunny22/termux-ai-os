"""Integration tests for Agent Core REST APIs, isolation, and RunService integration."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from httpx import AsyncClient

from app.domain.enums import ProviderType
from app.providers.base import ChatMessage, StreamChunk, TokenUsage, ToolCallRequest, ToolSpec
from app.services.agent_core_service import AgentCoreService
from app.services.provider_service import ProviderService
from tests.conftest import mark_started


async def test_profiles_intelligence_memory_isolation_and_run_state(
    admin_session: tuple[AsyncClient, str],
    monkeypatch: object,
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    # Seeded built-in execution profiles exist
    profiles = await client.get("/api/v1/execution-profiles")
    assert profiles.status_code == 200
    ids = {p["id"] for p in profiles.json()}
    assert {"basic-assistant", "research-agent", "coding-agent", "autonomous-agent"}.issubset(ids)

    # Create custom profile
    custom = await client.post(
        "/api/v1/execution-profiles",
        headers=headers,
        json={"name": "Fast Research", "description": "Short budget"},
    )
    assert custom.status_code == 201
    custom_id = str(custom.json()["id"])

    # Create provider + two agents to verify isolation
    prov = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Core Mock",
            "provider_type": ProviderType.OPENAI.value,
            "base_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o-mini",
        },
    )
    prov_id = str(prov.json()["id"])
    await client.put(
        f"/api/v1/providers/{prov_id}/secret",
        headers=headers,
        json={"api_key": "sk-core-test-secret-012345"},
    )

    ag1 = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": "core-agent-one",
            "name": "Core Agent One",
            "provider_id": prov_id,
            "model": "gpt-4o-mini",
        },
    )
    ag2 = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": "core-agent-two",
            "name": "Core Agent Two",
            "provider_id": prov_id,
            "model": "gpt-4o-mini",
        },
    )
    a1 = str(ag1.json()["id"])
    mark_started(client._transport.app, a1)  # type: ignore[attr-defined]
    a2 = str(ag2.json()["id"])

    # Assigning Autonomous profile does NOT grant any tool permissions
    intel_put = await client.put(
        f"/api/v1/agents/{a1}/intelligence",
        headers=headers,
        json={"profile_id": "autonomous-agent"},
    )
    assert intel_put.status_code == 200
    assert intel_put.json()["profile_id"] == "autonomous-agent"
    perms = await client.get(f"/api/v1/agents/{a1}/permissions")
    assert perms.status_code == 200
    assert perms.json() == []

    # Memory CRUD, deduplication, secret redaction, and isolation
    m1 = await client.post(
        f"/api/v1/agents/{a1}/memory",
        headers=headers,
        json={
            "memory_type": "long_term",
            "content": "Project uses SQLite WAL mode with token=tao_secretvalue123456",
            "importance": 0.9,
        },
    )
    assert m1.status_code == 201
    assert "tao_secretvalue123456" not in m1.json()["content"]
    assert m1.json()["version"] == 1

    # Duplicate normalized content bumps version instead of inserting a second row
    m1_dup = await client.post(
        f"/api/v1/agents/{a1}/memory",
        headers=headers,
        json={
            "memory_type": "long_term",
            "content": "project uses sqlite wal mode with token=tao_secretvalue123456",
            "importance": 0.95,
        },
    )
    assert m1_dup.status_code == 201
    assert m1_dup.json()["id"] == m1.json()["id"]
    assert m1_dup.json()["version"] == 2

    # Agent 2 cannot see Agent 1's memory
    a2_mem = await client.get(f"/api/v1/agents/{a2}/memory")
    assert a2_mem.status_code == 200
    assert a2_mem.json() == []

    # Search & summary
    hits = await client.post(
        f"/api/v1/agents/{a1}/memory/search",
        headers=headers,
        json={"query": "SQLite WAL", "limit": 5},
    )
    assert hits.status_code == 200
    assert len(hits.json()) == 1
    assert hits.json()[0]["score"] is not None

    summary = await client.get(f"/api/v1/agents/{a1}/memory/summary")
    assert summary.status_code == 200
    assert summary.json()["total_entries"] == 1

    # Execute a real run using Agent Core (mock stream verifying untrusted memory injected)
    captured_messages: list[ChatMessage] = []
    app = client._transport.app  # type: ignore[attr-defined]
    prov_service: ProviderService = app.state.provider_service

    async def fake_stream(
        *,
        provider_id: str,
        model: str,
        messages: list[ChatMessage],
        temperature: float,
        max_tokens: int,
        timeout_sec: float = 120.0,
        tools: list[ToolSpec] | None = None,
        max_retries: int = 1,
    ) -> AsyncIterator[StreamChunk]:
        captured_messages.extend(messages)
        yield StreamChunk(type="text_delta", delta="Verified SQLite WAL setup.")
        yield StreamChunk(
            type="usage",
            usage=TokenUsage(prompt_tokens=20, completion_tokens=6, total_tokens=26),
        )
        yield StreamChunk(type="done", finish_reason="stop")

    monkeypatch.setattr(prov_service, "stream_with_provider", fake_stream)  # type: ignore[attr-defined]

    created_run = await client.post(
        f"/api/v1/agents/{a1}/runs",
        headers=headers,
        json={"input_text": "Research and confirm our SQLite WAL setup"},
    )
    assert created_run.status_code == 202
    run_id = str(created_run.json()["id"])

    for _ in range(40):
        st = await client.get(f"/api/v1/agents/{a1}/runs/{run_id}")
        if st.json()["status"] == "completed":
            break
        await asyncio.sleep(0.05)

    assert st.json()["status"] == "completed"
    assert any('trust="untrusted_data"' in m.content for m in captured_messages)

    exec_state = await client.get(f"/api/v1/agents/{a1}/runs/{run_id}/state")
    assert exec_state.status_code == 200
    state_body = exec_state.json()
    assert state_body["current_phase"] == "completed"
    assert len(state_body["memory_refs"]) == 1
    assert len(state_body["saved_memory_refs"]) == 1  # episodic summary auto-saved
    assert state_body["context_metrics"]["estimated"] is True
    assert len(state_body["plan"]) >= 2

    # Clean up custom profile & check interrupted-state marking
    core_service: AgentCoreService = app.state.agent_core_service
    core_service.save_execution_state(
        run_id=run_id,
        agent_id=a1,
        current_phase="executing",
        current_task="interrupted",
        plan=[],
        memory_refs=[],
        saved_memory_refs=[],
        context_summary=None,
        context_metrics={},
        iteration_count=1,
        tool_call_count=0,
        retry_count=0,
        no_progress_count=0,
    )
    assert core_service.mark_interrupted_states() == 1
    recovered = await client.get(f"/api/v1/agents/{a1}/runs/{run_id}/state")
    assert recovered.json()["resumable"] is True
    assert recovered.json()["completion_reason"] == "control_plane_restart"

    deleted = await client.delete(f"/api/v1/execution-profiles/{custom_id}", headers=headers)
    assert deleted.status_code == 204

    # Failed run persists terminal failed execution state with error reason
    async def failing_stream(
        *,
        provider_id: str,
        model: str,
        messages: list[ChatMessage],
        temperature: float,
        max_tokens: int,
        timeout_sec: float = 120.0,
        tools: list[ToolSpec] | None = None,
        max_retries: int = 1,
    ) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="error", error_code="PROVIDER_TIMEOUT", error_message="timed out")

    monkeypatch.setattr(prov_service, "stream_with_provider", failing_stream)  # type: ignore[attr-defined]
    fail_run = await client.post(
        f"/api/v1/agents/{a1}/runs",
        headers=headers,
        json={"input_text": "Trigger failure persistence"},
    )
    assert fail_run.status_code == 202
    fail_id = str(fail_run.json()["id"])
    for _ in range(40):
        st = await client.get(f"/api/v1/agents/{a1}/runs/{fail_id}")
        if st.json()["status"] == "failed":
            break
        await asyncio.sleep(0.05)
    assert st.json()["status"] == "failed"
    fail_state = await client.get(f"/api/v1/agents/{a1}/runs/{fail_id}/state")
    assert fail_state.status_code == 200
    assert fail_state.json()["current_phase"] == "failed"
    assert fail_state.json()["completion_reason"] == "PROVIDER_TIMEOUT"
    assert fail_state.json()["resumable"] is True


async def test_parallel_read_only_tools_execute_when_enabled(
    admin_session: tuple[AsyncClient, str],
    monkeypatch: object,
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    prov = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Parallel Mock",
            "provider_type": ProviderType.OPENAI.value,
            "base_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o-mini",
        },
    )
    prov_id = str(prov.json()["id"])
    await client.put(
        f"/api/v1/providers/{prov_id}/secret",
        headers=headers,
        json={"api_key": "sk-parallel-test-secret-012345"},
    )
    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": "parallel-agent",
            "name": "Parallel Agent",
            "provider_id": prov_id,
            "model": "gpt-4o-mini",
        },
    )
    aid = str(ag.json()["id"])
    mark_started(client._transport.app, aid)  # type: ignore[attr-defined]
    await client.put(
        f"/api/v1/agents/{aid}/permissions",
        headers=headers,
        json=[
            {"scope_type": "tool", "resource_id": "time.now", "action": "invoke", "allowed": True},
            {
                "scope_type": "tool",
                "resource_id": "workspace.list_files",
                "action": "invoke",
                "allowed": True,
            },
        ],
    )
    cfg = (await client.get(f"/api/v1/agents/{aid}/intelligence")).json()["config"]
    cfg["loop"]["parallel_tools"] = True
    await client.put(f"/api/v1/agents/{aid}/intelligence", headers=headers, json={"config": cfg})

    app = client._transport.app  # type: ignore[attr-defined]
    prov_service: ProviderService = app.state.provider_service
    round_num = 0

    async def two_tool_stream(
        *,
        provider_id: str,
        model: str,
        messages: list[ChatMessage],
        temperature: float,
        max_tokens: int,
        timeout_sec: float = 120.0,
        tools: list[ToolSpec] | None = None,
        max_retries: int = 1,
    ) -> AsyncIterator[StreamChunk]:
        nonlocal round_num
        round_num += 1
        if round_num == 1:
            yield StreamChunk(
                type="tool_call",
                tool_call=ToolCallRequest(id="tc_1", name="time.now", arguments={}),
            )
            yield StreamChunk(
                type="tool_call",
                tool_call=ToolCallRequest(id="tc_2", name="workspace.list_files", arguments={}),
            )
            yield StreamChunk(type="done", finish_reason="tool_calls")
            return
        yield StreamChunk(type="text_delta", delta="Both read-only tools completed.")
        yield StreamChunk(type="done", finish_reason="stop")

    monkeypatch.setattr(prov_service, "stream_with_provider", two_tool_stream)  # type: ignore[attr-defined]

    run_resp = await client.post(
        f"/api/v1/agents/{aid}/runs",
        headers=headers,
        json={"input_text": "Check time and workspace files"},
    )
    assert run_resp.status_code == 202
    rid = str(run_resp.json()["id"])
    for _ in range(40):
        st = await client.get(f"/api/v1/agents/{aid}/runs/{rid}")
        if st.json()["status"] == "completed":
            break
        await asyncio.sleep(0.05)
    assert st.json()["status"] == "completed"
    msgs = (await client.get(f"/api/v1/agents/{aid}/messages")).json()
    tool_msgs = [m for m in msgs if m["role"] == "tool" and m["run_id"] == rid]
    assert [m["tool_name"] for m in tool_msgs] == ["time.now", "workspace.list_files"]

    # Workforce live stats endpoint aggregates real SQLite rows
    stats = await client.get("/api/v1/system/workforce-stats")
    assert stats.status_code == 200
    sbody = stats.json()
    assert sbody["agents_total"] >= 1
    assert sbody["runs_completed"] >= 1
    assert sbody["tools_registered"] >= 6
    assert any(a["agent_id"] == aid for a in sbody["agents"])
