"""Integration tests for provider test-connection, model discovery, and secret-free logs."""

from __future__ import annotations

import httpx
from httpx import AsyncClient

from app.domain.enums import ProviderType
from app.providers.base import ChatMessage
from app.providers.openai_adapter import OpenAIAdapter
from app.services.provider_service import ProviderService


async def test_provider_test_models_completion_and_redacted_logs(
    admin_session: tuple[AsyncClient, str],
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    # Inject a deterministic mock transport into the app's OpenAI adapter
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "custom-model-a"}]})
        return httpx.Response(
            200,
            json={
                "model": "custom-model-a",
                "choices": [{"message": {"content": "pong"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
            },
        )

    service: ProviderService = client._transport.app.state.provider_service  # type: ignore[attr-defined]
    service.registry.register(OpenAIAdapter(transport=httpx.MockTransport(mock_handler)))

    created = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Mock OpenAI",
            "provider_type": ProviderType.OPENAI.value,
            "base_url": "https://api.openai.com/v1",
            "default_model": "custom-model-a",
        },
    )
    assert created.status_code == 201
    provider_id = str(created.json()["id"])

    # Probe before key configured returns clean error
    missing_key_probe = await client.post(
        f"/api/v1/providers/{provider_id}/test",
        headers=headers,
    )
    assert missing_key_probe.status_code == 200
    assert missing_key_probe.json()["status"] == "error"

    secret = "sk-integration-secret-abcdef123456"
    await client.put(
        f"/api/v1/providers/{provider_id}/secret",
        headers=headers,
        json={"api_key": secret},
    )

    probe = await client.post(f"/api/v1/providers/{provider_id}/test", headers=headers)
    assert probe.status_code == 200
    assert probe.json()["status"] == "ok"
    assert probe.json()["model_count"] == 1
    assert secret not in probe.text

    models = await client.get(f"/api/v1/providers/{provider_id}/models")
    assert models.status_code == 200
    assert models.json()[0]["id"] == "custom-model-a"

    completion = await service.complete_with_provider(
        agent_id=None,
        provider_id=provider_id,
        model="custom-model-a",
        messages=[ChatMessage(role="user", content="ping")],
        temperature=0.0,
        max_tokens=32,
    )
    assert completion.text == "pong"
    assert completion.usage.total_tokens == 3

    logs = await client.get("/api/v1/logs")
    assert logs.status_code == 200
    assert secret not in logs.text
    assert any("tokens=3" in row["message"] for row in logs.json())
