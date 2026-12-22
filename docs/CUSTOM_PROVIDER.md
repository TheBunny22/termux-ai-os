# Custom AI Provider Manager & Anthropic Adapter

**Termux AI OS** supports user-registered inference endpoints through `provider_type = "custom"` and native Anthropic Messages API support via `provider_type = "anthropic"`.

## 1. Supported Protocols

| Provider Type | Adapter | Protocol | Auth Header |
|---|---|---|---|
| `anthropic` | `backend/app/providers/anthropic_adapter.py` | Anthropic Messages API (`/v1/models`, `/v1/messages`, SSE + tool use) | `x-api-key` + `anthropic-version: 2023-06-01` |
| `custom` (`openai_compatible`) | `CustomProviderAdapter` → `OpenAICompatibleAdapter` | OpenAI-compatible (`/models`, `/chat/completions`, SSE + tool calls) | `Authorization: Bearer <key>` (omitted when key empty & `auth_mode = "none"`) |
| `custom` (`anthropic_compatible`) | `CustomProviderAdapter` → `AnthropicAdapter` | Anthropic-compatible (`/v1/models`, `/v1/messages`, SSE + tool use) | `x-api-key` |

Suitable OpenAI-compatible self-hosted backends include Ollama, LM Studio, and vLLM (when configured with an explicit loopback opt-in for `http://127.0.0.1` / `localhost`).

> **Note:** Not all self-hosted endpoints implement identical request/response fields. Always run **Test** and **Verify Inference** against a configured provider before assigning it to an agent.

## 2. Configuration Schema (`options_json`)

```json
{
  "protocol": "openai_compatible",
  "auth_mode": "none",
  "allow_loopback_http": true,
  "custom_headers": { "X-Workspace": "local" },
  "manual_models": [
    {
      "id": "qwen2.5:7b",
      "name": "Qwen 2.5 7B",
      "context_window": 32768,
      "supports_streaming": true,
      "supports_tools": true,
      "enabled": true
    }
  ]
}
```

- **`protocol`**: `"openai_compatible"` (default) or `"anthropic_compatible"`.
- **`auth_mode`**: `"bearer"` (default), `"x_api_key"`, `"basic"`, or `"none"`. Credentials are **only** optional when `auth_mode == "none"`.
- **`allow_loopback_http`**: Defaults to `false` for `custom`. Plaintext `http://127.0.0.1`, `http://::1`, or `http://localhost` is rejected unless explicitly enabled per provider.
- **`custom_headers`**: Non-secret string headers only. Forbidden headers (`host`, `content-length`, `transfer-encoding`, `connection`, `authorization`, `x-api-key`, `x-goog-api-key`, `cookie`, `proxy-authorization`) and CRLF characters are stripped by `sanitize_custom_headers()`.
- **`manual_models`**: Up to 100 manually registered models. Merged ahead of live discovery in `GET /api/v1/providers/{id}/models` with `source: "manual"`; also returned as a fallback when upstream `/models` discovery fails.

## 3. Connection Test vs. Inference Verification

`POST /api/v1/providers/{provider_id}/test` accepts an optional JSON body:

```json
{ "verify_inference": true, "model": "qwen2.5:7b" }
```

- `verify_inference: false` (default) checks connectivity / model listing only (`inference_verified: false`).
- `verify_inference: true` additionally performs a minimal completion (`Reply with OK`, `max_tokens: 16`) and reports `"Connected, but inference test failed: ..."` if the endpoint is reachable but inference fails.

## 4. Agent Selection & Disabled Providers

- `AgentFormPage.tsx` labels disabled providers with `— disabled`.
- `ProviderService.complete_with_provider()` and `stream_with_provider()` both reject disabled providers with `PROVIDER_DISABLED` (HTTP 400).
- Providers are never silently switched to a fallback after a failure.

## 5. Dashboard UI

The **Providers** page (`/providers`) provides:
- Filter tabs: `All` | `Built-in` | `OpenCode` | `Custom`.
- Add/Edit modal supporting protocol, auth mode, explicit loopback HTTP toggle, non-secret custom headers JSON, and manual model registration.
- Enable/Disable toggle, separate **Test** and **Verify Inference** actions, and merged **Models** viewer (`· manual` tag).

## Related Documentation

- [OPENCODE_INTEGRATION.md](OPENCODE_INTEGRATION.md)
- [DATABASE_DESIGN.md](DATABASE_DESIGN.md)
- [API_SPECIFICATION.md](API_SPECIFICATION.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
