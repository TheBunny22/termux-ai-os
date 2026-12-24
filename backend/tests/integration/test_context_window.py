"""Prompts stay inside the context window during long chats and tool-heavy runs."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.core.token_budget import estimate_message_tokens, estimate_tokens
from app.providers.base import StreamChunk, ToolCallRequest
from tests.integration.test_run_reliability import _console, _run


async def test_tool_results_never_outgrow_the_window(tmp_path: Path) -> None:
    sizes: list[int] = []
    prompts: list[str] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        sizes.append(sum(estimate_message_tokens(m) for m in kw["messages"]))
        prompts.append("\n".join(m.content for m in kw["messages"]))
        step = len(sizes)
        if kw["tools"] and step <= 5:
            args = {"path": f"f{step}.txt"}
            call = ToolCallRequest(id=f"c{step}", name="workspace.read_file", arguments=args)
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            yield StreamChunk(type="text_delta", delta="done")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        grant = {
            "scope_type": "tool",
            "resource_id": "workspace.read_file",
            "action": "invoke",
            "allowed": True,
        }
        put = await c.put(f"/api/v1/agents/{aid}/permissions", json=[grant])
        assert put.status_code == 200
        workspace = app.state.settings.workspaces_dir / aid
        workspace.mkdir(parents=True, exist_ok=True)
        for i in range(1, 6):
            (workspace / f"f{i}.txt").write_text(f"line of file {i}\n" * 3500)

        run = await _run(c, aid, "Read every file")
        assert run["status"] == "completed", run

        limit = 32000 - 2048 - 1500  # default window, output reserve, safety margin
        assert len(sizes) >= 5
        assert max(sizes) <= limit
        # The newest result is kept in full; older ones are cut and marked.
        assert prompts[3].count("line of file 3") == 3500
        assert "characters removed" in prompts[3]

        state = await c.get(f"/api/v1/agents/{aid}/runs/{run['id']}/state")
        metrics = state.json()["context_metrics"]
        assert metrics["estimated_input_tokens"] >= max(sizes)
        assert metrics["overflow_warning"] is False
        assert "Shortened tool results to fit the context window." in metrics["notes"]


def test_estimate_does_not_undercount_non_latin_text() -> None:
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("समय सीमा") >= 7
