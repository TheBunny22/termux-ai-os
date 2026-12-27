"""Regression tests: blank answers, one broken tool, and requests left without an answer."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.core.history import UNANSWERED_NOTE
from app.core.intelligence import LoopConfig
from app.core.loop_controller import AgenticLoopController
from app.providers.base import StreamChunk, ToolCallRequest
from tests.integration.test_run_reliability import _console, _run


async def test_blank_answer_is_retried_with_more_output_tokens(tmp_path: Path) -> None:
    limits: list[int] = []

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        limits.append(kw["max_tokens"])
        if len(limits) > 1:
            yield StreamChunk(type="text_delta", delta="visible answer")
        yield StreamChunk(type="done", finish_reason="stop" if len(limits) > 1 else "length")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = stream
        done = await _run(c, aid, "question")

    assert (done["status"], done["output_text"]) == ("completed", "visible answer")
    assert len(limits) == 2
    assert limits[1] > limits[0]


async def test_blank_answer_twice_fails_instead_of_completing(tmp_path: Path) -> None:
    calls = 0

    async def stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        nonlocal calls
        calls += 1
        yield StreamChunk(type="done", finish_reason="length")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = stream
        failed = await _run(c, aid, "question")

    assert (failed["status"], failed["error_code"]) == ("failed", "EMPTY_RESPONSE")
    assert calls == 2


async def test_request_without_an_answer_is_closed_in_later_history(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []

    async def blank(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="done", finish_reason="length")

    async def good(**kw: Any) -> AsyncIterator[StreamChunk]:
        sent[:] = [(m.role, m.content) for m in kw["messages"] if m.role != "system"]
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = blank
        await _run(c, aid, "old request")
        app.state.provider_service.stream_with_provider = good
        await _run(c, aid, "second request")
        assert sent == [
            ("user", "old request"),
            ("assistant", UNANSWERED_NOTE),
            ("user", "second request"),
        ]

        # An answered request keeps its own answer and gets no note.
        await _run(c, aid, "third request")
        assert sent[2:] == [
            ("user", "second request"),
            ("assistant", "ok"),
            ("user", "third request"),
        ]


async def test_run_continues_with_other_tools_after_one_breaks(tmp_path: Path) -> None:
    results: list[dict[str, Any]] = []

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        step = sum(1 for m in kw["messages"] if m.role == "tool")
        if step < 2:
            # Missing arguments make this tool fail, with a different call each time.
            args = {"nonsense": step}
            call = ToolCallRequest(id=f"c{step}", name="workspace.read_file", arguments=args)
            yield StreamChunk(type="tool_call", tool_call=call)
        elif step == 2:
            assert kw["tools"], "the run was ended although another tool still works"
            call = ToolCallRequest(id="c2", name="time.now", arguments={})
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            results.extend(json.loads(m.content) for m in kw["messages"] if m.role == "tool")
            yield StreamChunk(type="text_delta", delta="done")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = stream
        grants = [
            {"scope_type": "tool", "resource_id": name, "action": "invoke", "allowed": True}
            for name in ("time.now", "workspace.read_file")
        ]
        resp = await c.put(f"/api/v1/agents/{aid}/permissions", json=grants)
        assert resp.status_code == 200, resp.text
        done = await _run(c, aid, "use both tools")

    assert (done["status"], done["output_text"]) == ("completed", "done")
    assert ["error" in r for r in results] == [True, True, False]


def test_loop_ends_when_every_tool_has_failed() -> None:
    config = LoopConfig(max_tool_calls=10, max_consecutive_failures=2, no_progress_threshold=2)
    ctrl = AgenticLoopController(config, ["a", "b"])
    for _ in range(2):
        ctrl.record_tool_outcome("a", ok=False, output="", error="down")
    assert ctrl.should_force_finalize() == (False, None)
    for _ in range(2):
        ctrl.record_tool_outcome("b", ok=False, output="", error="down")
    assert ctrl.should_force_finalize() == (True, "no_progress_detected")
