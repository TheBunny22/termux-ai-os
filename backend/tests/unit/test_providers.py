"""Mock-transport contract tests for OpenAI, Gemini, OpenRouter, DeepSeek, and llama.cpp."""

from __future__ import annotations

import json
import os

import httpx
import pytest

from app.domain.enums import ProviderType
from app.domain.errors import AppError
from app.providers.base import ChatMessage, CompletionRequest, ToolSpec
from app.providers.deepseek_adapter import DeepSeekAdapter
from app.providers.gemini_adapter import GeminiAdapter
from app.providers.llamacpp_adapter import LlamaCppAdapter
from app.providers.nvidia_adapter import NvidiaAdapter
from app.providers.openai_adapter import OpenAIAdapter
from app.providers.openrouter_adapter import OpenRouterAdapter


@pytest.mark.parametrize(
    ("adapter_cls", "base_url", "expected_type", "expected_model"),
    [
        (OpenAIAdapter, "https://api.openai.com/v1", ProviderType.OPENAI, "gpt-4o-mini"),
        (
            OpenRouterAdapter,
            "https://openrouter.ai/api/v1",
            ProviderType.OPENROUTER,
            "anthropic/claude-3.5-sonnet",
        ),
        (DeepSeekAdapter, "https://api.deepseek.com/v1", ProviderType.DEEPSEEK, "deepseek-chat"),
        (
            NvidiaAdapter,
            "https://integrate.api.nvidia.com/v1",
            ProviderType.NVIDIA,
            "nvidia/nemotron-3.5-lightning-30b-a3b",
        ),
    ],
)
async def test_openai_compatible_models_complete_and_stream(
    adapter_cls: type[OpenAIAdapter]
    | type[OpenRouterAdapter]
    | type[DeepSeekAdapter]
    | type[NvidiaAdapter],
    base_url: str,
    expected_type: ProviderType,
    expected_model: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk-test-key-123456"
        if expected_type == ProviderType.OPENROUTER:
            assert request.headers.get("x-title") == "Termux AI OS"

        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": expected_model, "context_length": 128000}]},
            )

        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == expected_model
        assert body["temperature"] == 0.3
        assert body["max_tokens"] == 200

        if body.get("stream"):
            sse = (
                'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":5,'
                '"completion_tokens":2,"total_tokens":7}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

        return httpx.Response(
            200,
            json={
                "model": expected_model,
                "choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            },
        )

    adapter = adapter_cls(transport=httpx.MockTransport(handler), max_retries=0)
    models = await adapter.list_models(base_url=base_url, api_key="sk-test-key-123456")
    assert len(models) == 1
    assert models[0].id == expected_model
    assert models[0].provider_type == expected_type
    assert models[0].context_window == 128000

    req = CompletionRequest(
        model=expected_model,
        messages=[ChatMessage(role="user", content="Say hi")],
        temperature=0.3,
        max_tokens=200,
    )
    comp = await adapter.complete(req, base_url=base_url, api_key="sk-test-key-123456")
    assert comp.text == "Hello"
    assert comp.usage.total_tokens == 6

    deltas: list[str] = []
    usage_total: int | None = None
    async for chunk in adapter.stream(req, base_url=base_url, api_key="sk-test-key-123456"):
        if chunk.type == "text_delta":
            deltas.append(chunk.delta)
        elif chunk.type == "usage" and chunk.usage:
            usage_total = chunk.usage.total_tokens
    assert "".join(deltas) == "Hello"
    assert usage_total == 7


@pytest.mark.parametrize(
    ("chat_status", "status", "message"),
    [
        (401, "error", "refused this key (401)"),
        (403, "error", "refused this key (403)"),
        (400, "ok", "Key accepted"),
        (422, "ok", "Key accepted"),
        (404, "ok", "could not be checked"),
        (500, "ok", "could not be checked"),
        (None, "ok", "could not be checked"),  # Timeout
    ],
)
async def test_nvidia_connection_test_checks_the_key(
    chat_status: int | None, status: str, message: str
) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):  # Public: answers whatever the key is.
            ids = ["nvidia/nvclip", "nvidia/nemotron-embed", "nvidia/nemotron-chat"]
            return httpx.Response(200, json={"data": [{"id": i} for i in ids]})
        body = json.loads(request.content)
        assert body["messages"] == []
        asked.append(body["model"])
        if chat_status is None:
            raise httpx.ReadTimeout("slow")
        if body["model"] != "nvidia/nemotron-chat":
            return httpx.Response(404, text="404 page not found")
        return httpx.Response(chat_status, json={"detail": "nvapi-planted-key-0123456789"})

    result = await NvidiaAdapter(
        transport=httpx.MockTransport(handler), max_retries=0
    ).test_connection(
        base_url="https://integrate.api.nvidia.com/v1", api_key="nvapi-planted-key-0123456789"
    )
    assert result.status == status
    assert message in result.message
    assert "planted" not in result.message
    assert asked[0] == "nvidia/nemotron-embed"


async def test_gemini_adapter_uses_header_key_and_normalizes_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        # Must NEVER put API key in URL query string
        assert "key=" not in str(request.url)
        assert request.headers["x-goog-api-key"] == "AIzaFakeSecretKey0123456789"

        if request.url.path == "/v1beta/models":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "inputTokenLimit": 1000000,
                        }
                    ]
                },
            )
        if ":streamGenerateContent" in request.url.path:
            sse = (
                'data: {"candidates":[{"content":{"parts":[{"text":"Hi "}]}}]}\n\n'
                'data: {"candidates":[{"content":{"parts":[{"text":"there"}]},'
                '"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":4,'
                '"candidatesTokenCount":2,"totalTokenCount":6}}\n\n'
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Gemini OK"}]}, "finishReason": "STOP"}
                ],
                "usageMetadata": {
                    "promptTokenCount": 3,
                    "candidatesTokenCount": 2,
                    "totalTokenCount": 5,
                },
            },
        )

    adapter = GeminiAdapter(transport=httpx.MockTransport(handler), max_retries=0)
    models = await adapter.list_models(
        base_url="https://generativelanguage.googleapis.com",
        api_key="AIzaFakeSecretKey0123456789",
    )
    assert models[0].id == "gemini-2.5-flash"

    req = CompletionRequest(
        model="gemini-2.5-flash",
        messages=[
            ChatMessage(role="system", content="Be brief"),
            ChatMessage(role="user", content="Ping"),
        ],
    )
    comp = await adapter.complete(
        req,
        base_url="https://generativelanguage.googleapis.com",
        api_key="AIzaFakeSecretKey0123456789",
    )
    assert comp.text == "Gemini OK"
    assert comp.usage.total_tokens == 5

    chunks: list[str] = []
    async for chunk in adapter.stream(
        req,
        base_url="https://generativelanguage.googleapis.com",
        api_key="AIzaFakeSecretKey0123456789",
    ):
        if chunk.type == "text_delta":
            chunks.append(chunk.delta)
    assert "".join(chunks) == "Hi there"


async def test_retry_on_transient_503_and_redact_echoed_secret_on_401() -> None:
    attempts = 0

    def transient_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, json={"error": {"message": "Temporary overload"}})
        return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]})

    adapter = OpenAIAdapter(transport=httpx.MockTransport(transient_handler), max_retries=2)
    models = await adapter.list_models(base_url="https://api.openai.com/v1", api_key="sk-ok-key123")
    assert attempts == 2
    assert models[0].id == "gpt-4o-mini"

    auth_attempts = 0
    secret = "sk-echoed-secret-value-999999"

    def bad_key_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal auth_attempts
        auth_attempts += 1
        return httpx.Response(401, json={"error": {"message": f"Invalid key {secret}"}})

    bad_adapter = OpenAIAdapter(transport=httpx.MockTransport(bad_key_handler), max_retries=2)
    with pytest.raises(AppError) as exc_info:
        await bad_adapter.list_models(base_url="https://api.openai.com/v1", api_key=secret)
    assert auth_attempts == 1  # Never retry auth failures
    assert exc_info.value.code == "PROVIDER_AUTH_ERROR"
    assert secret not in exc_info.value.message


async def test_llamacpp_adapter_is_clean_extensible_stub() -> None:
    adapter = LlamaCppAdapter()
    probe = await adapter.test_connection(base_url="http://127.0.0.1:8081/v1", api_key="")
    assert probe.status == "error"
    assert "M10" in probe.message
    with pytest.raises(AppError) as exc_info:
        await adapter.list_models(base_url="http://127.0.0.1:8081/v1", api_key="")
    assert exc_info.value.status_code == 501


async def test_stream_timeout_and_empty_http_error_are_descriptive() -> None:
    def raise_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("")

    def raise_connect(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("")

    req = CompletionRequest(
        model="gemini-3.5-flash",
        messages=[ChatMessage(role="user", content="Hi")],
        timeout_sec=12.0,
    )
    assert (
        CompletionRequest(
            model="gemini-3.5-flash",
            messages=[ChatMessage(role="user", content="Hi")],
        ).timeout_sec
        == 120.0
    )

    for adapter, base in (
        (
            GeminiAdapter(transport=httpx.MockTransport(raise_timeout)),
            "https://generativelanguage.googleapis.com",
        ),
        (OpenAIAdapter(transport=httpx.MockTransport(raise_timeout)), "https://api.openai.com/v1"),
    ):
        chunks = [c async for c in adapter.stream(req, base_url=base, api_key="k")]
        assert len(chunks) == 1
        assert chunks[0].type == "error"
        assert chunks[0].error_code == "PROVIDER_TIMEOUT"
        assert chunks[0].error_message == "Provider request timed out after 12s."

    for adapter, base in (
        (
            GeminiAdapter(transport=httpx.MockTransport(raise_connect)),
            "https://generativelanguage.googleapis.com",
        ),
        (OpenAIAdapter(transport=httpx.MockTransport(raise_connect)), "https://api.openai.com/v1"),
    ):
        chunks = [c async for c in adapter.stream(req, base_url=base, api_key="k")]
        assert chunks[0].type == "error"
        assert chunks[0].error_message == "ConnectError"


async def test_gemini_and_openai_tool_call_streaming() -> None:
    def gemini_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["tools"][0]["functionDeclarations"][0]["name"] == "web_search"
        sse = (
            'data: {"candidates":[{"content":{"parts":[{"functionCall":{"name":"web_search",'
            '"args":{"query":"AI news"}},"thoughtSignature":"sig-abc"}]},'
            '"finishReason":"STOP"}]}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    def openai_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["tools"][0]["function"]["name"] == "web_search"
        sse = (
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1",'
            '"function":{"name":"web_search","arguments":"{\\"query\\": "}}]}}]}\n\n'
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            '"function":{"arguments":"\\"AI news\\"}"}}]},"finish_reason":"tool_calls"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    req = CompletionRequest(
        model="test-model",
        messages=[ChatMessage(role="user", content="search")],
        tools=[
            ToolSpec(
                name="web_search",
                description="Search web",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {"query": {"type": "string"}},
                },
            )
        ],
    )
    g_chunks = [
        c
        async for c in GeminiAdapter(transport=httpx.MockTransport(gemini_handler)).stream(
            req, base_url="https://generativelanguage.googleapis.com", api_key="k"
        )
    ]
    g_tcs = [c.tool_call for c in g_chunks if c.type == "tool_call" and c.tool_call]
    assert len(g_tcs) == 1
    assert g_tcs[0].name == "web_search"
    assert g_tcs[0].arguments == {"query": "AI news"}
    assert g_tcs[0].metadata.get("thought_signature") == "sig-abc"

    o_chunks = [
        c
        async for c in OpenAIAdapter(transport=httpx.MockTransport(openai_handler)).stream(
            req, base_url="https://api.openai.com/v1", api_key="k"
        )
    ]
    o_tcs = [c.tool_call for c in o_chunks if c.type == "tool_call" and c.tool_call]
    assert len(o_tcs) == 1
    assert o_tcs[0].id == "call_1"
    assert o_tcs[0].arguments == {"query": "AI news"}


@pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"),
    reason="No live OPENAI_API_KEY configured in environment.",
)
async def test_live_openai_models_if_configured() -> None:
    adapter = OpenAIAdapter()
    result = await adapter.test_connection(
        base_url="https://api.openai.com/v1",
        api_key=os.environ["OPENAI_API_KEY"],
    )
    assert result.status == "ok"
