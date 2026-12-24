"""Separate chats per agent: isolation, defaults, access, delegation, and migration."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.db.connection import Database, utc_now_iso
from app.db.migrator import DEFAULT_MIGRATIONS_DIR, apply_migrations
from app.providers.base import ChatMessage, StreamChunk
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
