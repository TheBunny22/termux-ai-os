# OpenCode Provider Integration

Dedicated adapter for integrating an **OpenCode HTTP server** (`opencode serve`) into **Termux AI OS** via `provider_type = "opencode"`.

## 1. Integration Mode & Verification Status

| Property | Value |
|---|---|
| Adapter | `backend/app/providers/opencode_adapter.py` (`OpenCodeAdapter`) |
| Protocol | Official OpenCode Server HTTP API (`opencode serve`) |
| Default base URL | `http://127.0.0.1:4096` (loopback HTTP opt-in enabled by default for `opencode`) |
| Auth modes | `basic` (default: username `opencode`, password in AES-256-GCM vault), `bearer`, `none` |
| Termux host binary | **Not installed** on this Termux device (`command -v opencode` not found; not in Termux `pkg` repos; `opencode-ai@1.19.6` on npm ships `linux`/`darwin`/`win32` binaries only — no native `android`/Bionic build) |
| Test status | Verified via `httpx.MockTransport` unit tests; **not** live-tested against a running `opencode serve` instance |

## 2. Verified Server Routes Used

`OpenCodeAdapter` calls **only** these routes:

- `GET /global/health` — Connection probe (`healthy`, `version`).
- `GET /config/providers` — Dynamic model discovery (maps `<providerID>/<modelID>` and context limits; falls back to `options.manual_models` when unavailable).
- `POST /session` — Creates a **new isolated session per completion** so unrelated agents or conversations never share OpenCode session state.
- `POST /session/{sessionID}/message` — Sends prompt parts and optional `{ providerID, modelID }` model reference.
- `POST /session/{sessionID}/abort` — Best-effort abort if a completion fails or is cancelled.

> **Streaming honesty:** `POST /session/{id}/message` returns the completed structured message. `OpenCodeAdapter.stream()` executes once and emits the real response chunk without simulating token-by-token streaming.

## 3. Security Controls

- **No shell execution:** Never invokes `/session/{id}/shell` and never runs arbitrary shell commands supplied via the UI.
- **No private reasoning leakage:** `_extract_opencode_text()` extracts only `type == "text"` parts; `type == "reasoning"` parts are discarded.
- **Credential isolation:** Passwords/tokens are stored write-only in `provider_secrets` (AES-256-GCM). `options_json` holds only non-secret config (`auth_mode`, `username`, `allow_loopback_http`, sanitized `custom_headers`, `manual_models`).
- **Header sanitization:** Forbidden auth and hop-by-hop headers (`Authorization`, `x-api-key`, `Host`, `Cookie`, etc.) and CRLF sequences are stripped from `custom_headers`.
- **Disabled-provider enforcement:** Disabled OpenCode providers cannot execute via `ProviderService.complete_with_provider()` or `stream_with_provider()` (`PROVIDER_DISABLED`).

## 4. Configuration Options (`options_json`)

```json
{
  "auth_mode": "basic",
  "username": "opencode",
  "allow_loopback_http": true,
  "custom_headers": { "X-Client": "termux-ai-os" },
  "manual_models": [
    { "id": "anthropic/claude-sonnet", "name": "Claude Sonnet", "context_window": 200000 }
  ]
}
```

## 5. Termux & Remote Usage

Because the `opencode` executable is not installed on this Android/Termux host:

1. Run `opencode serve --hostname 127.0.0.1 --port 4096` on a compatible host (or inside a remote machine reachable over a private VPN such as Tailscale/WireGuard, preferably behind HTTPS).
2. In the dashboard **Providers → OpenCode** tab, configure the base URL, authentication mode, and password/token (stored in the encrypted vault).
3. Use **Test** to probe `/global/health`, and **Verify Inference** to run a minimal completion against the selected default model.

## Related Documentation

- [CUSTOM_PROVIDER.md](CUSTOM_PROVIDER.md)
- [API_SPECIFICATION.md](API_SPECIFICATION.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
- [TERMUX_SETUP.md](TERMUX_SETUP.md)
