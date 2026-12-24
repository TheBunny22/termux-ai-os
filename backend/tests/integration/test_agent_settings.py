"""Every agent setting must change what a run really does."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from app.core.history import repair_tool_pairs
from app.core.intelligence import ContextConfig
from app.core.token_budget import TokenBudgetManager
from app.providers.base import ChatMessage, StreamChunk, ToolCallRequest, ToolSpec
from tests.integration.test_run_reliability import _console, _run, _wait

GRANT_TIME = [
    {"scope_type": "tool", "resource_id": "time.now", "action": "invoke", "allowed": True}
]
PLANNED_TASK = "Research and compare three phones, then build a checklist"


def _greedy_model(requests: list[dict[str, Any]], per_reply: int = 1) -> Callable[..., Any]:
    """Asks for tools in every reply for as long as tools are offered."""

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        requests.append({**kw, "messages": list(kw["messages"])})
        if not kw["tools"]:
            yield StreamChunk(type="text_delta", delta="final answer")
            return
        for i in range(per_reply):
            call_id = f"{len(requests)}-{i}"
            call = ToolCallRequest(id=call_id, name="time.now", arguments={"n": call_id})
            yield StreamChunk(type="tool_call", tool_call=call)

    return stream


async def _save(c: Any, agent_id: str, **sections: dict[str, Any]) -> dict[str, Any]:
    """Change some settings and keep the rest, as the Intelligence screen does."""
    url = f"/api/v1/agents/{agent_id}/intelligence"
    config = (await c.get(url)).json()["config"]
    for name, values in sections.items():
        config[name] |= values
    saved = await c.put(url, json={"config": config})
    assert saved.status_code == 200, saved.text
    return dict(saved.json()["config"])


async def _tool_results(c: Any, agent_id: str, run_id: str) -> list[str]:
    rows = (await c.get(f"/api/v1/agents/{agent_id}/messages")).json()
    return [r["metadata"]["status"] for r in rows if r["run_id"] == run_id and r["role"] == "tool"]


# ── Limits ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("iterations", "calls", "expected"), [(1, 20, 1), (3, 20, 3), (12, 12, 12), (20, 2, 2)]
)
async def test_run_stops_at_the_smaller_limit(
    tmp_path: Path, iterations: int, calls: int, expected: int
) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, aid):
        await c.put(f"/api/v1/agents/{aid}/permissions", json=GRANT_TIME)
        await _save(c, aid, loop={"max_iterations": iterations, "max_tool_calls": calls})
        app.state.provider_service.stream_with_provider = _greedy_model(requests)

        run = await _run(c, aid, "go")

        assert (run["status"], run["output_text"]) == ("completed", "final answer")
        assert await _tool_results(c, aid, run["id"]) == ["ok"] * expected
        # One last reply without tools writes the answer.
        assert [bool(r["tools"]) for r in requests] == [True] * expected + [False]


async def test_zero_tool_calls_turns_tools_off(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []

    async def insists(**kw: Any) -> AsyncIterator[StreamChunk]:
        requests.append(kw)
        if len(requests) == 1:  # some models call tools that were never offered
            call = ToolCallRequest(id="x", name="time.now", arguments={})
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            yield StreamChunk(type="text_delta", delta="answer without tools")

    async with _console(tmp_path) as (app, c, aid):
        await c.put(f"/api/v1/agents/{aid}/permissions", json=GRANT_TIME)
        await _save(c, aid, loop={"max_tool_calls": 0})
        app.state.provider_service.stream_with_provider = insists

        run = await _run(c, aid, "what time is it?")

        assert (run["status"], run["output_text"]) == ("completed", "answer without tools")
        assert not any(r["tools"] for r in requests)
        assert "ok" not in await _tool_results(c, aid, run["id"])


@pytest.mark.parametrize("parallel", [False, True])
async def test_tool_call_limit_applies_inside_one_reply(tmp_path: Path, parallel: bool) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, aid):
        await c.put(f"/api/v1/agents/{aid}/permissions", json=GRANT_TIME)
        await _save(c, aid, loop={"max_tool_calls": 4, "parallel_tools": parallel})
        app.state.provider_service.stream_with_provider = _greedy_model(requests, per_reply=10)

        run = await _run(c, aid, "go")

        assert run["status"] == "completed"
        assert await _tool_results(c, aid, run["id"]) == ["ok"] * 4 + ["skipped"] * 6
        # Providers reject a request in which any tool call has no result.
        sent: list[ChatMessage] = requests[-1]["messages"]
        assert len([m for m in sent if m.role == "tool"]) == 10
        assert repair_tool_pairs(sent) == sent


async def test_parallel_setting_runs_lookups_side_by_side(tmp_path: Path) -> None:
    running = peak = 0

    async def slow_lookup(_arguments: dict[str, Any], _context: Any) -> str:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return "found"

    async with _console(tmp_path) as (app, c, aid):
        names = ["web_search", "workspace.read_file"]
        grants = [{**GRANT_TIME[0], "resource_id": name} for name in names]
        assert (await c.put(f"/api/v1/agents/{aid}/permissions", json=grants)).status_code == 200
        for name in names:
            app.state.tool_registry._handlers[name] = slow_lookup

        async def asks_twice(**kw: Any) -> AsyncIterator[StreamChunk]:
            if kw["messages"][-1].role == "tool":
                yield StreamChunk(type="text_delta", delta="done")
                return
            for name, args in zip(names, [{"query": "phones"}, {"path": "a.txt"}], strict=True):
                call = ToolCallRequest(id=name, name=name, arguments=args)
                yield StreamChunk(type="tool_call", tool_call=call)

        app.state.provider_service.stream_with_provider = asks_twice
        peaks = []
        for parallel in (False, True):
            await _save(c, aid, loop={"parallel_tools": parallel})
            peak = 0
            run = await _run(c, aid, "look both up")
            assert await _tool_results(c, aid, run["id"]) == ["ok", "ok"]
            peaks.append(peak)
        assert peaks == [1, 2]


async def test_step_limit_from_the_api_is_shown_until_settings_replace_it(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, aid):
        url = f"/api/v1/agents/{aid}"
        await c.put(f"{url}/permissions", json=GRANT_TIME)
        params = {"temperature": 0.2, "max_tokens": 512, "max_tool_steps": 2}
        assert (await c.patch(url, json={"parameters": params})).status_code == 200
        app.state.provider_service.stream_with_provider = _greedy_model(requests)

        shown = (await c.get(f"{url}/intelligence")).json()["config"]["loop"]["max_iterations"]
        run = await _run(c, aid, "go")
        assert (shown, len(await _tool_results(c, aid, run["id"]))) == (2, 2)

        await _save(c, aid, loop={"max_iterations": 9, "max_tool_calls": 9})
        run = await _run(c, aid, "go again")
        assert len(await _tool_results(c, aid, run["id"])) == 9
        kept = (await c.get(url)).json()["parameters"]
        assert (kept["temperature"], kept["max_tokens"]) == (0.2, 512)


# ── Start, Stop, Disable ────────────────────────────────────────────────────


async def test_agent_works_only_while_started(tmp_path: Path) -> None:
    release = asyncio.Event()

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        if kw["messages"][-1].content == "slow":
            await release.wait()
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = stream
        url = f"/api/v1/agents/{aid}"
        done = await _run(c, aid, "hello")
        assert done["status"] == "completed"

        agent = (await c.get(url)).json()
        body = {"provider_id": agent["provider_id"], "model": agent["model"]}
        created = await c.post("/api/v1/agents", json={"slug": "fresh", "name": "Fresh", **body})
        never_started = f"/api/v1/agents/{created.json()['id']}"
        refused = await c.post(f"{never_started}/runs", json={"input_text": "hi"})
        assert refused.status_code == 409, refused.text
        assert "Start" in refused.json()["error"]["message"]
        assert (await c.get(f"{never_started}/runs")).json() == []
        assert (await c.get(f"{never_started}/conversations")).json() == []

        for action in ("stop", "disable"):
            assert (await c.post(f"{url}/enable")).status_code == 200
            assert (await c.post(f"{url}/start")).status_code == 200, action
            busy = await c.post(f"{url}/runs", json={"input_text": "slow"})
            assert busy.status_code == 202, busy.text

            assert (await c.post(f"{url}/{action}")).status_code == 200

            assert (await _wait(c, aid, busy.json()["id"]))["status"] == "cancelled"
            again = await c.post(f"{url}/runs", json={"input_text": "still there?"})
            retry = await c.post(f"{url}/runs/{done['id']}/retry")
            rpc = await c.post(
                "/api/v1/rpc",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "agent.run.create",
                    "params": {"agent_id": aid, "input_text": "still there?"},
                },
            )
            assert (again.status_code, retry.status_code) == (409, 409), action
            assert rpc.json()["error"]["data"]["domain_code"] == "CONFLICT"

        assert (await c.post(f"{url}/start")).status_code == 409  # disabled stays off
        await c.post(f"{url}/enable")
        assert (await c.post(f"{url}/start")).status_code == 200
        assert (await _run(c, aid, "back again"))["status"] == "completed"
        await app.state.supervisor.shutdown()


# ── Memory, planning, defaults ──────────────────────────────────────────────


async def test_no_memory_sends_only_the_current_message(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _greedy_model(requests)
        await _save(c, aid, memory={"enabled": False}, context={"history_budget": 0})
        await _run(c, aid, "my name is Asha")
        await _run(c, aid, "what is my name?")

        assert not any("Asha" in m.content for m in requests[-1]["messages"])


async def test_memory_tools_are_off_when_memory_is_off(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    grants = [
        {"scope_type": "tool", "resource_id": name, "action": "invoke", "allowed": True}
        for name in ("memory_search", "memory_store")
    ]
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _greedy_model(requests)
        url = f"/api/v1/agents/{aid}"
        await c.put(f"{url}/permissions", json=grants)
        store = {"tool_name": "memory_store", "arguments": {"content": "Asha likes green tea"}}
        search = {"tool_name": "memory_search", "arguments": {"query": "green tea"}}

        assert (await c.post(f"{url}/tools/invoke", json=store)).json()["status"] == "ok"
        await _run(c, aid, "with memory")
        first_run = len(requests)
        await _save(c, aid, memory={"enabled": False})
        await _run(c, aid, "without memory")

        offered = [{t.name for t in r["tools"] or []} for r in requests]
        assert offered[0] == {"memory_search", "memory_store"}
        assert offered[first_run] == set()
        for call in (store, search):
            refused = await c.post(f"{url}/tools/invoke", json=call)
            assert "Memory is turned off" in refused.text
            assert "green tea" not in refused.text


async def test_plan_reaches_the_model_only_when_planning_is_on(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _greedy_model(requests)
        run_ids = []
        for enabled in (True, False):
            await _save(c, aid, planning={"enabled": enabled, "max_steps": 2})
            run_ids.append((await _run(c, aid, PLANNED_TASK))["id"])

        with_plan, without = [r["messages"][0].content for r in requests]
        plan = (await c.get(f"/api/v1/agents/{aid}/runs/{run_ids[0]}/state")).json()["plan"]
        assert len(plan) == 2
        assert all(step["title"] in with_plan for step in plan)
        assert "[Plan]" not in without


def test_tool_reserve_keeps_room_for_results_in_a_long_chat() -> None:
    tool = ToolSpec(name="t", description="", input_schema={})
    chat = [ChatMessage(role="user", content="x" * 400) for _ in range(100)]

    def free_tokens(reserve: int, tools: list[ToolSpec]) -> int:
        config = ContextConfig(
            context_window=8192, history_budget=256000, tool_reserve=reserve, auto_compact=False
        )
        built = TokenBudgetManager().build(
            config=config,
            system_prompt="s",
            memory_block="",
            history=chat,
            current_user="hi",
            tools=tools,
        )
        return built.metrics.available_budget

    assert free_tokens(0, [tool]) < 200
    assert 2000 <= free_tokens(2000, [tool]) < 2200
    assert free_tokens(2000, []) < 200  # no tools, nothing to keep room for
    # A reserve larger than the window still leaves half of the room to the chat.
    assert 2000 < free_tokens(64000, [tool]) < 2500


async def test_new_agents_use_the_default_restart_policy(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, _aid):
        await c.patch("/api/v1/settings", json={"default_restart_policy": "never"})
        base = {"name": "New One", "model": "m"}
        plain = await c.post("/api/v1/agents", json={**base, "slug": "plain"})
        chosen = await c.post(
            "/api/v1/agents", json={**base, "slug": "chosen", "restart_policy": "always"}
        )
        assert plain.json()["restart_policy"] == "never"
        assert chosen.json()["restart_policy"] == "always"
