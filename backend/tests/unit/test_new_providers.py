"""Tests for Anthropic, OpenCode, Custom providers, and migration 0002."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient

from app.db.connection import Database
from app.db.migrator import apply_migrations
from app.domain.enums import ProviderType
from app.domain.errors import AppError
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import ChatMessage, CompletionRequest, ToolSpec
from app.providers.custom_adapter import CustomProviderAdapter, sanitize_custom_headers
from app.providers.opencode_adapter import OpenCodeAdapter
from app.services.provider_service import ProviderService


async def test_anthropic_adapter_models_complete_and_stream_with_tools() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "sk-ant-test-key-12345"
        assert request.headers["anthropic-version"] == "2023-06-01"
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-3-5-sonnet", "display_name": "Claude 3.5 Sonnet"}]},
            )
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "claude-3-5-sonnet"
        assert body["system"] == "Be concise"
        if body.get("stream"):
            sse = (
                'data: {"type":"message_start","message":{"usage":{"input_tokens":10}}}\n\n'
                'data: {"type":"content_block_start","index":0,'
                '"content_block":{"type":"text","text":""}}\n\n'
                'data: {"type":"content_block_delta","index":0,'
                '"delta":{"type":"text_delta","text":"Hi "}}\n\n'
                'data: {"type":"content_block_start","index":1,'
                '"content_block":{"type":"tool_use","id":"tu_1","name":"web_fetch","input":{}}}\n\n'
                'data: {"type":"content_block_delta","index":1,'
                '"delta":{"type":"input_json_delta","partial_json":"{\\"url\\":\\"https://a.test\\"}"}}\n\n'
                'data: {"type":"content_block_stop","index":1}\n\n'
                'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},'
                '"usage":{"output_tokens":5}}\n\n'
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
        return httpx.Response(
            200,
            json={
                "model": "claude-3-5-sonnet",
                "content": [{"type": "text", "text": "Hello Anthropic"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 4, "output_tokens": 3},
            },
        )

    adapter = AnthropicAdapter(transport=httpx.MockTransport(handler), max_retries=0)
    models = await adapter.list_models(
        base_url="https://api.anthropic.com", api_key="sk-ant-test-key-12345"
    )
    assert len(models) == 1
    assert models[0].id == "claude-3-5-sonnet"
    assert models[0].name == "Claude 3.5 Sonnet"

    req = CompletionRequest(
        model="claude-3-5-sonnet",
        messages=[
            ChatMessage(role="system", content="Be concise"),
            ChatMessage(role="user", content="Ping"),
        ],
        tools=[
            ToolSpec(
                name="web_fetch",
                description="Fetch URL",
                input_schema={"type": "object"},
            )
        ],
        temperature=0.1,
        max_tokens=128,
    )
    comp = await adapter.complete(
        req, base_url="https://api.anthropic.com", api_key="sk-ant-test-key-12345"
    )
    assert comp.text == "Hello Anthropic"
    assert comp.usage.total_tokens == 7

    deltas: list[str] = []
    tool_calls = []
    usage_total: int | None = None
    async for chunk in adapter.stream(
        req, base_url="https://api.anthropic.com", api_key="sk-ant-test-key-12345"
    ):
        if chunk.type == "text_delta":
            deltas.append(chunk.delta)
        elif chunk.type == "tool_call" and chunk.tool_call:
            tool_calls.append(chunk.tool_call)
        elif chunk.type == "usage" and chunk.usage:
            usage_total = chunk.usage.total_tokens
    assert "".join(deltas) == "Hi "
    assert len(tool_calls) == 1
    assert tool_calls[0].name == "web_fetch"
    assert tool_calls[0].arguments == {"url": "https://a.test"}
    assert usage_total == 15


async def test_anthropic_adapter_redacts_secret_on_error() -> None:
    secret = "sk-ant-super-secret-xyz987"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Invalid key {secret}")

    adapter = AnthropicAdapter(transport=httpx.MockTransport(handler), max_retries=0)
    req = CompletionRequest(
        model="claude-3-5-sonnet",
        messages=[ChatMessage(role="user", content="hi")],
    )
    chunks = [
        c async for c in adapter.stream(req, base_url="https://api.anthropic.com", api_key=secret)
    ]
    assert chunks[0].type == "error"
    assert secret not in (chunks[0].error_message or "")


async def test_opencode_adapter_isolated_session_strips_reasoning_and_never_calls_shell() -> None:
    seen_paths: list[str] = []
    expected_basic = base64.b64encode(b"opencode:pw123").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(f"{request.method} {request.url.path}")
        assert "/shell" not in request.url.path
        assert request.headers["authorization"] == f"Basic {expected_basic}"
        if request.url.path == "/global/health":
            return httpx.Response(200, json={"healthy": True, "version": "1.2.3"})
        if request.url.path == "/config/providers":
            return httpx.Response(
                200,
                json={
                    "providers": [
                        {
                            "id": "anthropic",
                            "models": {
                                "claude-sonnet": {
                                    "name": "Claude Sonnet",
                                    "limit": {"context": 200000},
                                }
                            },
                        }
                    ]
                },
            )
        if request.method == "POST" and request.url.path == "/session":
            return httpx.Response(200, json={"id": "sess_isolated_1"})
        if request.method == "POST" and request.url.path == "/session/sess_isolated_1/message":
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == {"providerID": "anthropic", "modelID": "claude-sonnet"}
            return httpx.Response(
                200,
                json={
                    "info": {"tokens": {"input": 12, "output": 8}},
                    "parts": [
                        {"type": "reasoning", "text": "PRIVATE_CHAIN_OF_THOUGHT"},
                        {"type": "text", "text": "Public answer only"},
                    ],
                },
            )
        return httpx.Response(404)

    adapter = OpenCodeAdapter(
        auth_mode="basic",
        username="opencode",
        transport=httpx.MockTransport(handler),
        allow_loopback_http=True,
        max_retries=0,
    )
    probe = await adapter.test_connection(base_url="http://127.0.0.1:4096", api_key="pw123")
    assert probe.status == "ok"
    assert "1.2.3" in probe.message

    models = await adapter.list_models(base_url="http://127.0.0.1:4096", api_key="pw123")
    assert len(models) == 1
    assert models[0].id == "anthropic/claude-sonnet"
    assert models[0].context_window == 200000

    req = CompletionRequest(
        model="anthropic/claude-sonnet",
        messages=[ChatMessage(role="user", content="Explain")],
    )
    chunks = [
        c async for c in adapter.stream(req, base_url="http://127.0.0.1:4096", api_key="pw123")
    ]
    text_out = "".join(c.delta for c in chunks if c.type == "text_delta")
    assert text_out == "Public answer only"
    assert "PRIVATE_CHAIN_OF_THOUGHT" not in text_out
    assert any(c.type == "usage" and c.usage and c.usage.total_tokens == 20 for c in chunks)
    assert "POST /session" in seen_paths
    assert "POST /session/sess_isolated_1/message" in seen_paths


async def test_opencode_adapter_unhealthy_bearer_and_abort_on_failure() -> None:
    aborted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok-xyz"
        if request.url.path == "/global/health":
            return httpx.Response(200, json={"healthy": False})
        if request.url.path == "/session":
            return httpx.Response(200, json={"id": "sess_fail"})
        if request.url.path == "/session/sess_fail/message":
            return httpx.Response(500, text="boom")
        if request.url.path == "/session/sess_fail/abort":
            aborted.append("sess_fail")
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    adapter = OpenCodeAdapter(
        auth_mode="bearer",
        transport=httpx.MockTransport(handler),
        allow_loopback_http=True,
        max_retries=0,
    )
    probe = await adapter.test_connection(base_url="http://127.0.0.1:4096", api_key="tok-xyz")
    assert probe.status == "error"

    req = CompletionRequest(model="m", messages=[ChatMessage(role="user", content="hi")])
    with pytest.raises(AppError):
        await adapter.complete(req, base_url="http://127.0.0.1:4096", api_key="tok-xyz")
    assert aborted == ["sess_fail"]


def test_sanitize_custom_headers_blocks_sensitive_and_crlf() -> None:
    cleaned = sanitize_custom_headers(
        {
            "Authorization": "Bearer evil",
            "x-api-key": "secret",
            "Host": "evil.example",
            "Cookie": "a=b",
            "X-Bad\r\nHeader": "val",
            "X-Good": "bad\nvalue",
            "X-Client-Version": "1.0",
            "X-Count": 123,
        }
    )
    assert cleaned == {"X-Client-Version": "1.0"}


async def test_custom_adapter_dispatches_protocols_and_enforces_loopback_opt_in() -> None:
    def openai_handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert request.headers.get("x-org") == "termux"
        return httpx.Response(
            200,
            json={
                "model": "local-qwen",
                "choices": [{"message": {"content": "ok-local"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    # Loopback HTTP rejected when opt-in is False
    strict = CustomProviderAdapter(
        options={"protocol": "openai_compatible", "allow_loopback_http": False},
        transport=httpx.MockTransport(openai_handler),
    )
    with pytest.raises(AppError):
        await strict.complete(
            CompletionRequest(
                model="local-qwen",
                messages=[ChatMessage(role="user", content="hi")],
            ),
            base_url="http://127.0.0.1:11434/v1",
            api_key="",
        )

    # Allowed when opt-in is True, passwordless local endpoint omits Authorization header
    local_adapter = CustomProviderAdapter(
        options={
            "protocol": "openai_compatible",
            "allow_loopback_http": True,
            "custom_headers": {"X-Org": "termux", "Authorization": "Bearer drop-me"},
        },
        transport=httpx.MockTransport(openai_handler),
    )
    resp = await local_adapter.complete(
        CompletionRequest(model="local-qwen", messages=[ChatMessage(role="user", content="hi")]),
        base_url="http://127.0.0.1:11434/v1",
        api_key="",
    )
    assert resp.text == "ok-local"

    # Anthropic-compatible dispatch
    def ant_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "ant-local"
        return httpx.Response(
            200,
            json={"model": "claude-proxy", "content": [{"type": "text", "text": "ok-ant"}]},
        )

    ant_adapter = CustomProviderAdapter(
        options={"protocol": "anthropic_compatible", "allow_loopback_http": True},
        transport=httpx.MockTransport(ant_handler),
    )
    ant_resp = await ant_adapter.complete(
        CompletionRequest(model="claude-proxy", messages=[ChatMessage(role="user", content="hi")]),
        base_url="http://127.0.0.1:9000",
        api_key="ant-local",
    )
    assert ant_resp.text == "ok-ant"


def test_migration_0002_preserves_existing_provider_and_agent_fk(tmp_path: Path) -> None:
    db = Database(tmp_path / "db" / "upgrade.db")
    mig_dir = Path(__file__).resolve().parents[2] / "app" / "db" / "migrations"
    only_0001 = tmp_path / "migs"
    only_0001.mkdir()
    (only_0001 / "0001_initial.sql").write_text(
        (mig_dir / "0001_initial.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert apply_migrations(db, only_0001) == ["0001_initial"]

    ts = "2026-12-21T00:00:00Z"
    db.execute(
        """
        INSERT INTO provider_configs (
            id, name, provider_type, base_url, default_model, enabled,
            options_json, last_test_status, created_at, updated_at
        ) VALUES (?, ?, 'gemini', ?, ?, 1, '{}', 'ok', ?, ?);
        """,
        (
            "prov-g1",
            "Gemini",
            "https://generativelanguage.googleapis.com",
            "gemini-3.5-flash-lite",
            ts,
            ts,
        ),
    )
    db.execute(
        """
        INSERT INTO agents (
            id, slug, name, description, provider_id, model, system_prompt,
            lifecycle_state, desired_state, restart_policy, max_restarts,
            heartbeat_interval_sec, max_concurrent_runs, workspace_dir,
            parameters_json, created_at, updated_at
        ) VALUES (?, 'a1', 'Agent 1', '', 'prov-g1', 'gemini-3.5-flash-lite', '',
                  'created', 'stopped', 'on_failure', 3, 10, 1, 'ws/a1', '{}', ?, ?);
        """,
        ("ag-1", ts, ts),
    )

    assert apply_migrations(db, mig_dir) == [
        "0002_opencode_custom_providers",
        "0003_agent_core",
        "0004_skills",
        "0005_conversations",
        "0006_memory_vectors",
    ]
    assert db.fetch_all("PRAGMA foreign_key_check;") == []
    prov = db.fetch_one("SELECT name, provider_type FROM provider_configs WHERE id = 'prov-g1';")
    assert prov is not None
    assert str(prov["name"]) == "Gemini"
    assert str(prov["provider_type"]) == "gemini"
    agent = db.fetch_one("SELECT provider_id FROM agents WHERE id = 'ag-1';")
    assert agent is not None
    assert str(agent["provider_id"]) == "prov-g1"


async def test_provider_service_manual_models_disabled_block_and_verify_inference(
    admin_session: tuple[AsyncClient, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    # Stub adapter factory to avoid real network calls
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(404, text="not supported")
        return httpx.Response(500, text="inference unavailable")

    service: ProviderService = client._transport.app.state.provider_service  # type: ignore[attr-defined]
    monkeypatch.setattr(
        service,
        "_adapter_for",
        lambda provider_type, options: CustomProviderAdapter(
            options=options, transport=httpx.MockTransport(handler)
        ),
    )

    created = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Local Ollama",
            "provider_type": ProviderType.CUSTOM.value,
            "base_url": "http://127.0.0.1:11434/v1",
            "default_model": "qwen2.5:7b",
            "options": {
                "protocol": "openai_compatible",
                "auth_mode": "none",
                "allow_loopback_http": True,
                "custom_headers": {"Authorization": "Bearer strip-me", "X-Env": "dev"},
                "manual_models": [
                    {"id": "qwen2.5:7b", "name": "Qwen 2.5 7B", "context_window": 32768}
                ],
            },
        },
    )
    assert created.status_code == 201
    body = created.json()
    provider_id = str(body["id"])
    assert "Authorization" not in (body["options"].get("custom_headers") or {})
    assert body["options"]["custom_headers"] == {"X-Env": "dev"}

    # /models falls back to manual model when upstream /models returns 404
    models_resp = await client.get(f"/api/v1/providers/{provider_id}/models")
    assert models_resp.status_code == 200
    assert models_resp.json()[0]["id"] == "qwen2.5:7b"
    assert models_resp.json()[0]["source"] == "manual"

    # /models returns 200 ok while /chat/completions fails 500 -> verify_inference distinguishes!
    def conn_ok_inf_fail(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})
        return httpx.Response(500, text="model overloaded")

    monkeypatch.setattr(
        service,
        "_adapter_for",
        lambda provider_type, options: CustomProviderAdapter(
            options=options, transport=httpx.MockTransport(conn_ok_inf_fail)
        ),
    )
    conn_probe = await client.post(
        f"/api/v1/providers/{provider_id}/test",
        headers=headers,
        json={"verify_inference": False},
    )
    assert conn_probe.status_code == 200
    assert conn_probe.json()["status"] == "ok"
    assert conn_probe.json()["inference_verified"] is False

    inf_probe = await client.post(
        f"/api/v1/providers/{provider_id}/test",
        headers=headers,
        json={"verify_inference": True, "model": "qwen2.5:7b"},
    )
    assert inf_probe.status_code == 200
    assert inf_probe.json()["status"] == "error"
    assert inf_probe.json()["inference_verified"] is False
    assert "inference test failed" in inf_probe.json()["message"].lower()

    # Disable provider and confirm stream_with_provider blocks execution
    patched = await client.patch(
        f"/api/v1/providers/{provider_id}",
        headers=headers,
        json={"enabled": False},
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False

    with pytest.raises(AppError) as exc_info:
        async for _ in service.stream_with_provider(
            provider_id=provider_id,
            model="qwen2.5:7b",
            messages=[ChatMessage(role="user", content="hi")],
            temperature=0.0,
            max_tokens=16,
        ):
            pass
    assert exc_info.value.code == "PROVIDER_DISABLED"
