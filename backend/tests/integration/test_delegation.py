"""Agent delegation and log retention tests."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.providers.base import StreamChunk, ToolCallRequest
from tests.conftest import mark_started
from tests.integration.test_run_reliability import _console, _run, _wait

GRANT = [{"scope_type": "tool", "resource_id": "agent_delegate", "action": "invoke"}]


async def _teammate(c: Any, lead_id: str, *, granted: bool = True, slug: str = "helper") -> str:
    lead = (await c.get(f"/api/v1/agents/{lead_id}")).json()
    body = {
        "slug": slug,
        "name": f"Agent {slug}",
        "description": "Checks facts",
        "provider_id": lead["provider_id"],
        "model": lead["model"],
    }
    created = await c.post("/api/v1/agents", json=body)
    assert created.status_code == 201, created.text
    helper_id = str(created.json()["id"])
    mark_started(c._transport.app, helper_id)
    for agent_id in [lead_id, helper_id] if granted else [lead_id]:
        url = f"/api/v1/agents/{agent_id}/permissions"
        resp = await c.put(url, json=[{**g, "allowed": True} for g in GRANT])
        assert resp.status_code == 200, resp.text
    return helper_id


def _delegating_stream(requests: list[dict[str, Any]], *, hang: bool = False) -> Any:
    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        requests.append(kw)
        last = kw["messages"][-1]
        if last.content == "lead task":
            args = {"agent": "helper", "task": "sub task"}
            call = ToolCallRequest(id="d1", name="agent_delegate", arguments=args)
            yield StreamChunk(type="tool_call", tool_call=call)
        elif last.content == "sub task":
            if hang:
                await asyncio.sleep(60)
            yield StreamChunk(type="text_delta", delta="helper answer")
        else:
            yield StreamChunk(type="text_delta", delta="done")

    return stream


async def test_delegation_returns_answer_and_is_one_level_deep(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead)
        app.state.provider_service.stream_with_provider = _delegating_stream(requests)

        assert (await _run(c, lead, "lead task"))["status"] == "completed"
        lead_first, helper_call, lead_second = requests
        assert "- helper: Checks facts" in lead_first["messages"][0].content
        assert not helper_call["tools"]  # a delegated run cannot delegate again
        result = json.loads(lead_second["messages"][-1].content)
        assert result["answer"] == "helper answer"

        child = (await c.get(f"/api/v1/agents/{helper}/runs")).json()[0]
        assert (child["id"], child["status"]) == (result["run_id"], "completed")
        assert not app.state.run_service._delegated_runs


async def test_delegation_requires_both_agents_to_be_granted(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead, granted=False)
        app.state.provider_service.stream_with_provider = _delegating_stream(requests)

        # A model can still emit the call even though the tool was never offered.
        await _run(c, lead, "lead task")
        assert not requests[0]["tools"]
        assert "Unknown teammate" in requests[1]["messages"][-1].content
        assert (await c.get(f"/api/v1/agents/{helper}/runs")).json() == []

        # The manual tool endpoint has no parent run, so it cannot start one either.
        body = {"tool_name": "agent_delegate", "arguments": {"agent": "helper", "task": "x"}}
        manual = await c.post(f"/api/v1/agents/{lead}/tools/invoke", json=body)
        assert manual.json()["status"] == "error"


async def test_cancelling_lead_run_cancels_delegated_run(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead)
        app.state.provider_service.stream_with_provider = _delegating_stream(requests, hang=True)
        url = f"/api/v1/agents/{lead}/runs"
        run_id = (await c.post(url, json={"input_text": "lead task"})).json()["id"]
        for _ in range(250):
            if len(requests) == 2:
                break
            await asyncio.sleep(0.02)

        await c.post(f"{url}/{run_id}/cancel")
        assert (await _wait(c, lead, run_id))["status"] == "cancelled"
        child_id = (await c.get(f"/api/v1/agents/{helper}/runs")).json()[0]["id"]
        assert (await _wait(c, helper, child_id))["status"] == "cancelled"


async def test_teammate_failure_reaches_lead_as_tool_error(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    healthy = _delegating_stream(requests)

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        if kw["messages"][-1].content == "sub task":
            raise RuntimeError("teammate broke")
        async for chunk in healthy(**kw):
            yield chunk

    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead)
        app.state.provider_service.stream_with_provider = stream

        assert (await _run(c, lead, "lead task"))["status"] == "completed"
        assert "helper run failed" in requests[-1]["messages"][-1].content
        assert (await c.get(f"/api/v1/agents/{helper}/runs")).json()[0]["status"] == "failed"
        assert not app.state.run_service._delegated_runs


async def test_busy_teammate_is_refused_without_leaving_records(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead)
        app.state.db.execute("UPDATE agents SET max_concurrent_runs = 1 WHERE id = ?;", (helper,))
        app.state.provider_service.stream_with_provider = _delegating_stream(requests, hang=True)
        url = f"/api/v1/agents/{helper}/runs"
        busy_id = (await c.post(url, json={"input_text": "sub task"})).json()["id"]

        assert (await _run(c, lead, "lead task"))["status"] == "completed"
        assert "maximum concurrent runs" in requests[-1]["messages"][-1].content
        assert [r["id"] for r in (await c.get(url)).json()] == [busy_id]
        query = "SELECT id FROM agent_conversations WHERE agent_id = ? AND source = 'delegated';"
        assert app.state.db.fetch_all(query, (helper,)) == []

        await c.post(f"{url}/{busy_id}/cancel")
        assert (await _wait(c, helper, busy_id))["status"] == "cancelled"


async def test_delegated_run_is_audited_with_its_parent(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, lead):
        helper = await _teammate(c, lead)
        app.state.provider_service.stream_with_provider = _delegating_stream([])
        parent_id = (await _run(c, lead, "lead task"))["id"]
        child_id = (await c.get(f"/api/v1/agents/{helper}/runs")).json()[0]["id"]

        row = app.state.db.fetch_one(
            "SELECT * FROM audit_logs WHERE action = 'run.created' AND target_id = ?;", (child_id,)
        )
        assert (row["actor_type"], row["actor_id"]) == ("system", lead)
        assert json.loads(row["metadata_json"]) == {"parent_run_id": parent_id}


async def test_prune_logs_removes_only_expired_entries(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, _c, _aid):
        db = app.state.db
        repo = app.state.system_service._system
        db.execute("DELETE FROM event_logs;")
        for message in ("old", "new"):
            repo.append_log(level="info", category="system", source="test", message=message)
        db.execute(
            "UPDATE event_logs SET created_at = '2020-01-01T00:00:00.000Z' WHERE message = 'old';"
        )
        repo.prune_logs(1)
        assert [r["message"] for r in db.fetch_all("SELECT message FROM event_logs;")] == ["new"]


async def test_teammates_are_isolated_by_team_prefix(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, admin_id):
        vs_lead = await _teammate(c, admin_id, slug="vs-orchestrator")
        await _teammate(c, admin_id, slug="vs-video-engineer")
        qh_lead = await _teammate(c, admin_id, slug="qh-orchestrator")
        await _teammate(c, admin_id, slug="qh-engineering-lead")

        run_svc = app.state.run_service
        vs_seen = {str(r["slug"]) for r in run_svc._teammates(vs_lead)}
        qh_seen = {str(r["slug"]) for r in run_svc._teammates(qh_lead)}
        admin_seen = {str(r["slug"]) for r in run_svc._teammates(admin_id)}

        assert vs_seen == {"vs-video-engineer"}
        assert qh_seen == {"qh-engineering-lead"}
        assert {
            "vs-orchestrator", "vs-video-engineer", "qh-orchestrator", "qh-engineering-lead",
        } <= admin_seen
