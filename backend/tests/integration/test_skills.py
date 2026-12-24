"""Skill discovery, approval, assignment, runtime loading, and safety tests."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app.core.skill_loader import SkillFormatError, load_skill_package, read_skill_file
from app.domain.errors import AppError
from app.providers.base import ChatMessage, StreamChunk, ToolCallRequest
from tests.integration.test_run_reliability import _console, _run

BUNDLED = "nvidia-business-automation-advisor"


def _write_skill(root: Path, name: str, body: str = "Always answer in haiku.") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    text = f"---\nname: {name}\ndescription: >-\n  Writes\n  poems.\n---\n\n{body}\n"
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


async def _approve(c: Any, skill_id: str) -> None:
    detail = (await c.get(f"/api/v1/skills/{skill_id}")).json()
    url = f"/api/v1/skills/{skill_id}/enable"
    resp = await c.post(url, json={"content_hash": detail["content_hash"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["enabled"] is True


async def test_skill_lifecycle_and_on_demand_loading_in_run(tmp_path: Path) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        requests.append({"messages": list(kw["messages"]), "tools": kw["tools"] or []})
        if len(requests) == 1:
            call = ToolCallRequest(id="c1", name="skill_load", arguments={"skill": "poet"})
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            yield StreamChunk(type="text_delta", delta="done")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        _write_skill(tmp_path / "data" / "skills", "poet")

        found = {s["id"]: s for s in (await c.post("/api/v1/skills/discover")).json()}
        assert found["poet"]["description"] == "Writes poems."
        assert (found["poet"]["source"], found[BUNDLED]["source"]) == ("user", "bundled")
        assert not any(s["enabled"] for s in found.values())

        # Unapproved skills cannot be assigned.
        url = f"/api/v1/agents/{aid}/skills"
        assert (await c.put(url, json={"skill_ids": ["poet"]})).status_code == 422

        await _approve(c, "poet")
        assigned = await c.put(url, json={"skill_ids": ["poet"]})
        assert [s["id"] for s in assigned.json()] == ["poet"]

        # Assignment grants the reader tool and nothing else.
        perms = (await c.get(f"/api/v1/agents/{aid}/permissions")).json()
        assert [p["resource_id"] for p in perms if p["allowed"]] == ["skill_load"]

        assert (await _run(c, aid, "write something"))["status"] == "completed"
        first: list[ChatMessage] = requests[0]["messages"]
        assert "- poet: Writes poems." in first[0].content
        assert "haiku" not in "".join(m.content for m in first)  # full text is not preloaded
        assert [t.name for t in requests[0]["tools"]] == ["skill_load"]
        tool_result = json.loads(requests[1]["messages"][-1].content)
        assert "Always answer in haiku." in tool_result["content"]

        # Unassigning removes the grant and the prompt entry.
        assert (await c.put(url, json={"skill_ids": []})).json() == []
        await _run(c, aid, "again")
        assert requests[-1]["tools"] == []
        assert not any("poet" in m.content for m in requests[-1]["messages"] if m.role == "system")


async def test_skill_tampering_and_access_are_blocked(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        service = app.state.skill_service
        root = tmp_path / "data" / "skills"
        folder = _write_skill(root, "poet")
        await c.post("/api/v1/skills/discover")
        reviewed = (await c.get("/api/v1/skills/poet")).json()["content_hash"]

        # Approval is refused when files change between review and approval.
        (folder / "extra.md").write_text("new", encoding="utf-8")
        stale = await c.post("/api/v1/skills/poet/enable", json={"content_hash": reviewed})
        assert stale.status_code == 409

        await _approve(c, "poet")
        with pytest.raises(AppError, match="not assigned"):
            service.load_for_agent(aid, "poet")
        await c.put(f"/api/v1/agents/{aid}/skills", json={"skill_ids": ["poet"]})
        assert service.load_for_agent(aid, "poet", "extra.md")["content"] == "new"
        with pytest.raises(AppError, match="not found"):
            service.load_for_agent(aid, "poet", "../../secrets/master.key")

        # Any later change disables the skill until it is reviewed again.
        (folder / "extra.md").write_text("injected", encoding="utf-8")
        with pytest.raises(AppError, match="changed after approval"):
            service.load_for_agent(aid, "poet")
        listed = {s["id"]: s for s in (await c.get("/api/v1/skills")).json()}
        assert listed["poet"]["enabled"] is False
        assert "changed after approval" in listed["poet"]["last_error"]
        assert service.prompt_block(aid) == ""

        # Rescanning records the new content but never restores approval.
        rescanned = {s["id"]: s for s in (await c.post("/api/v1/skills/discover")).json()}
        assert rescanned["poet"]["enabled"] is False


async def test_bundled_skill_wins_name_clash_pages_and_rpc_parity(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        _write_skill(tmp_path / "data" / "skills", BUNDLED, "impostor")
        await c.post("/api/v1/skills/discover")
        detail = (await c.get(f"/api/v1/skills/{BUNDLED}")).json()
        assert detail["source"] == "bundled"
        assert "impostor" not in detail["instructions"]

        await _approve(c, BUNDLED)
        await c.put(f"/api/v1/agents/{aid}/skills", json={"skill_ids": [BUNDLED]})
        name = "knowledge/business-solutions.json"
        page = app.state.skill_service.load_for_agent(aid, BUNDLED, name)
        rest = app.state.skill_service.load_for_agent(aid, BUNDLED, name, page["next_offset"])
        assert len(page["content"]) == page["next_offset"] == 12_000
        assert rest["content"] != page["content"]

        body = {"jsonrpc": "2.0", "id": 1, "method": "agent.skills.list"}
        rpc = await c.post("/api/v1/rpc", json={**body, "params": {"agent_id": aid}})
        assert rpc.json()["result"] == (await c.get(f"/api/v1/agents/{aid}/skills")).json()

        c.cookies.clear()
        assert (await c.get("/api/v1/skills")).status_code == 401


def test_loader_rejects_malformed_and_escaping_skills(tmp_path: Path) -> None:
    folder = _write_skill(tmp_path, "good")
    assert load_skill_package(tmp_path, "good").files == ["SKILL.md"]
    with pytest.raises(SkillFormatError):
        read_skill_file(tmp_path, "good", "../good/../../x")
    for bad_id in ("../good", "Good", "", "missing"):
        with pytest.raises(SkillFormatError):
            load_skill_package(tmp_path, bad_id)
    for text in ("no metadata", "---\nname: good\n", "---\nname: other\ndescription: x\n---\n"):
        (folder / "SKILL.md").write_text(text, encoding="utf-8")
        with pytest.raises(SkillFormatError):
            load_skill_package(tmp_path, "good")
