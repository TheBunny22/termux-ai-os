"""Separate chats per agent: isolation, defaults, access, delegation, and migration."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from httpx import AsyncClient

from app.core.intelligence import AgentIntelligenceConfig
from app.db.connection import Database, utc_now_iso
from app.db.migrator import DEFAULT_MIGRATIONS_DIR, apply_migrations
from app.domain.enums import ProviderType
from app.providers.base import ChatMessage, CompletionResponse, StreamChunk, TokenUsage
from tests.integration.test_run_reliability import _console, _run, _wait


async def test_chats_do_not_share_history(tmp_path: Path) -> None:
    sent: list[ChatMessage] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        sent[:] = kw["messages"]
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        base = f"/api/v1/agents/{aid}"
        first = await _run(c, aid, "Plan the garden")

        second = (await c.post(f"{base}/conversations")).json()
        again = (await c.post(f"{base}/conversations")).json()
        assert again["id"] == second["id"] != first["conversation_id"]

        # Without a chat ID, a run continues the most recent chat.
        run = await _run(c, aid, "Fix the engine")
        assert run["conversation_id"] == second["id"]
        assert not [m for m in sent if m.role == "user" and m.content == "Plan the garden"]

        body = {"input_text": "Which plants?", "conversation_id": first["conversation_id"]}
        back = (await c.post(f"{base}/runs", json=body)).json()
        await _wait(c, aid, back["id"])
        history = [m.content for m in sent if m.role == "user"]
        assert any(text.endswith("Plan the garden") for text in history)
        assert "Fix the engine" not in history

        params = {"conversation_id": second["id"]}
        shown = (await c.get(f"{base}/messages", params=params)).json()
        assert [m["content"] for m in shown] == ["Fix the engine", "ok"]
        runs = (await c.get(f"{base}/runs", params=params)).json()
        assert [r["id"] for r in runs] == [run["id"]]
        chats = (await c.get(f"{base}/conversations")).json()
        assert [x["title"] for x in chats] == ["Plan the garden", "Fix the engine"]

        retried = (await c.post(f"{base}/runs/{run['id']}/retry")).json()
        assert retried["conversation_id"] == second["id"]
        await _wait(c, aid, retried["id"])


async def test_chat_ids_are_scoped_to_their_agent(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, aid):
        agent = (await c.get(f"/api/v1/agents/{aid}")).json()
        payload = {
            "slug": "other-agent",
            "name": "Other",
            "description": "x",
            "model": "m",
            "provider_id": agent["provider_id"],
        }
        other = (await c.post("/api/v1/agents", json=payload)).json()["id"]
        foreign = (await c.post(f"/api/v1/agents/{other}/conversations")).json()["id"]

        base = f"/api/v1/agents/{aid}"
        params = {"conversation_id": foreign}
        assert (await c.get(f"{base}/messages", params=params)).status_code == 404
        assert (await c.get(f"{base}/runs", params=params)).status_code == 404
        body = {"input_text": "hi", "conversation_id": foreign}
        assert (await c.post(f"{base}/runs", json=body)).status_code == 404
        assert (await c.post("/api/v1/agents/missing/conversations")).status_code == 404

        rpc = {"jsonrpc": "2.0", "id": 1, "method": "agent.conversation.create"}
        created = (await c.post("/api/v1/rpc", json={**rpc, "params": {"agent_id": aid}})).json()
        rpc["method"] = "agent.conversation.list"
        listed = (await c.post("/api/v1/rpc", json={**rpc, "params": {"agent_id": aid}})).json()
        assert [x["id"] for x in listed["result"]] == [created["result"]["id"]]

        c.cookies.clear()
        assert (await c.get(f"{base}/conversations")).status_code == 401


def test_existing_messages_move_into_one_chat(tmp_path: Path) -> None:
    old = tmp_path / "migrations"
    old.mkdir()
    for path in DEFAULT_MIGRATIONS_DIR.glob("000[1-4]_*.sql"):
        shutil.copy(path, old)
    db = Database(tmp_path / "test.db")
    apply_migrations(db, old)
    now = utc_now_iso()
    for agent in ("a1", "a2"):
        db.execute(
            """
            INSERT INTO agents (id, slug, name, model, workspace_dir, created_at, updated_at)
            VALUES (?, ?, ?, 'm', ?, ?, ?);
            """,
            (agent, agent, agent, agent, now, now),
        )
    for i in range(3):
        db.execute(
            "INSERT INTO agent_messages (id, agent_id, role, content, created_at) "
            "VALUES (?, 'a1', 'user', 'hi', ?);",
            (f"m{i}", now),
        )

    assert apply_migrations(db)[0] == "0005_conversations"
    chats = db.fetch_all("SELECT * FROM agent_conversations;")
    assert [(r["agent_id"], r["title"]) for r in chats] == [("a1", "Earlier chat")]
    moved = db.fetch_all("SELECT DISTINCT conversation_id FROM agent_messages;")
    assert [r["conversation_id"] for r in moved] == [chats[0]["id"]]
    assert db.fetch_all("PRAGMA foreign_key_check;") == []


async def _rpc(c: AsyncClient, method: str, **params: str) -> dict[str, Any]:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    result: dict[str, Any] = (await c.post("/api/v1/rpc", json=body)).json()
    return result


async def test_chats_can_be_renamed(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, aid):
        base = f"/api/v1/agents/{aid}/conversations"
        chat = (await c.post(base)).json()["id"]
        renamed = await c.patch(f"{base}/{chat}", json={"title": "  Garden  "})
        assert (renamed.status_code, renamed.json()["title"]) == (200, "Garden")

        # A chosen name is not replaced by the first message.
        await _run(c, aid, "Plan the garden")
        assert [x["title"] for x in (await c.get(base)).json()] == ["Garden"]

        for bad in ({"title": "   "}, {"title": "x" * 81}, {}, {"title": "a", "summary": "b"}):
            assert (await c.patch(f"{base}/{chat}", json=bad)).status_code == 422
        assert (await c.patch(f"{base}/missing", json={"title": "a"})).status_code == 404

        ids = {"agent_id": aid, "conversation_id": chat}
        result = await _rpc(c, "agent.conversation.rename", **ids, title="Plants")
        assert result["result"]["title"] == "Plants"


async def test_deleting_a_chat_keeps_memories_and_other_chats(tmp_path: Path) -> None:
    release = asyncio.Event()

    async def fake_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="text_delta", delta="ok")
        await release.wait()

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        agent = f"/api/v1/agents/{aid}"
        base = f"{agent}/conversations"
        run = (await c.post(f"{agent}/runs", json={"input_text": "Plan the garden"})).json()
        chat = run["conversation_id"]
        busy = await c.delete(f"{base}/{chat}")
        assert busy.status_code == 409
        release.set()
        assert (await _wait(c, aid, run["id"]))["status"] == "completed"

        other = (await c.post(base)).json()["id"]
        await _run(c, aid, "Fix the engine")
        memories = len((await c.get(f"{agent}/memory")).json())
        assert memories > 0

        foreign = f"/api/v1/agents/missing/conversations/{chat}"
        assert (await c.delete(foreign)).status_code == 404
        assert (await c.delete(f"{base}/{chat}")).status_code == 204
        assert (await c.delete(f"{base}/{chat}")).status_code == 404

        assert [x["id"] for x in (await c.get(base)).json()] == [other]
        assert (await c.get(f"{agent}/runs/{run['id']}")).status_code == 404
        texts = [m["content"] for m in (await c.get(f"{agent}/messages")).json()]
        assert texts == ["Fix the engine", "ok"]
        assert len((await c.get(f"{agent}/memory")).json()) == memories

        gone = await _rpc(c, "agent.conversation.delete", agent_id=aid, conversation_id=other)
        assert gone["result"] == {"deleted": True}
        assert (await c.get(base)).json() == []


async def test_summaries_can_use_a_cheaper_model(tmp_path: Path) -> None:
    models: list[str] = []
    fail = True

    async def fake_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="text_delta", delta="answer " * 60)

    async def fake_complete(**kw: Any) -> CompletionResponse:
        models.append(kw["model"])
        if fail:
            raise RuntimeError("boom")
        return CompletionResponse(
            text="notes",
            model=kw["model"],
            provider_type=ProviderType.OPENAI,
            usage=TokenUsage(total_tokens=321),
        )

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        app.state.provider_service.complete_with_provider = fake_complete
        config = AgentIntelligenceConfig()
        config.context.history_budget = 300
        config.context.summary_model = "cheap-model"
        body = {"config": config.model_dump()}
        res = await c.put(f"/api/v1/agents/{aid}/intelligence", json=body)
        assert res.status_code == 200, res.text

        async def logged() -> str:
            for _ in range(50):
                await asyncio.sleep(0.02)
                rows = (await c.get(f"/api/v1/agents/{aid}/logs?category=run")).json()
                text = " ".join(r["message"] for r in rows if "older" in r["message"])
                if ("Could not" if fail else "Summarized") in text:
                    return text
            return ""

        for i in range(3):
            await _run(c, aid, f"question {i}")
        assert "'cheap-model' (RuntimeError)" in await logged()
        fail = False
        await _run(c, aid, "one more question")
        assert "(321 tokens)" in await logged()
        assert set(models) == {"cheap-model"}
