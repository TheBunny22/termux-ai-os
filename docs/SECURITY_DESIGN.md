# Termux AI OS — Security Design & Threat Model

> **Status:** Milestone M0 (Security Baseline)  
> **Alignment:** Enforces `AGENTS.md` Section 3 and the audit checklist in `.opencode/agents/security-reviewer.md`.

---

## 1. Security Posture & Trust Boundaries

```text
[ Untrusted Client Input / Mobile Browser / Network ]
          │  (Auth + RBAC + CSRF + Origin + Input Validation + Rate Limits)
          ▼
[ FastAPI Control Plane — Trusted Core ]
   ├── Encrypted Secret Vault (only place API keys are decrypted)
   ├── Policy Engine (RBAC, tool permissions, SSRF guard, path guard)
   ├── Audit Logger (immutable security trail + secret redaction)
   └──► [ Outbound HTTPS Providers / Approved MCP Servers ] (SSRF-guarded)
   └──► [ Isolated Agent Workers ] (no keys, no DB, restricted cwd, NDJSON IPC)
   └──► [ Registered Tools / Plugins ] (default-deny, timeout, output caps)
```

### Assets to Protect
1. Cloud provider API keys (`OpenAI`, `Gemini`, `OpenRouter`, `DeepSeek`).
2. User passwords, session tokens, Bearer API tokens, and vault master key.
3. Android device / Termux `$HOME` filesystem and host OS commands.
4. Control-plane availability, memory, and storage on a resource-constrained phone.
5. Integrity of agent configs, permissions, audit logs, and backups.

---

## 2. Authentication & Session Security

1. **First-Run Bootstrap (No Open Registration):**
   - When `users` is empty, the backend generates a one-time cryptographically random **bootstrap token** printed once to stdout (or accepted via `TERMUX_AI_OS_BOOTSTRAP_TOKEN`).
   - `POST /api/v1/auth/setup` requires that token and immediately disables setup once the initial `admin` user is created.
2. **Password Hashing:**
   - Preferred: `hashlib.scrypt` (Python stdlib, OpenSSL-backed on both Windows and Termux — zero native pip build failures) or `argon2id` if `argon2-cffi` is available cleanly.
   - Constant-time comparison via `hmac.compare_digest`.
   - Minimum password policy: 10+ characters (no arbitrary legacy ceiling).
3. **Brute-Force Protection:**
   - Per-account progressive lockout after 5 consecutive failed logins (e.g., 60 s -> 5 min -> 15 min) + IP-based rate limit on `/auth/login`.
   - Generic failure message (`Invalid credentials`) to prevent username enumeration.
4. **Browser Sessions:**
   - 256-bit CSPRNG opaque token stored in `HttpOnly; SameSite=Strict` cookie (`Secure` enabled whenever served over HTTPS / configured TLS proxy).
   - Database stores **only SHA-256 hash** of the session token.
   - Default TTL: 24 h absolute, 2 h idle timeout (configurable in settings).
   - Password change revokes all other active sessions.
5. **CSRF Protection:**
   - Every session pairs with a CSPRNG CSRF token returned via `/auth/login` and `/auth/me` (kept in JS memory only, never `localStorage`).
   - All state-changing cookie-authenticated requests (`POST`/`PUT`/`PATCH`/`DELETE`) **must** present a matching `X-CSRF-Token` header verified via constant-time compare against stored hash.
6. **Scoped API Tokens:**
   - Generated with prefix `tao_` + 256-bit random secret; **shown once** on creation; stored hashed in `api_tokens`.
   - Restricted by explicit scopes (`agents:read|write|control`, `runs:execute`, `approvals:decide`, `logs:read|control`, `providers:read|control`, `settings:read|control`, `tools:read|control`) and optional expiry. The dashboard suggests `agents:read` and `runs:execute`. Give `approvals:decide` only to a client that a person uses: with it, a program can approve its own agents' tools.
   - Scope checks fail closed: only session (cookie) logins skip them and keep role-based access; any other caller must hold the scope.
   - A token can create tokens only with scopes it holds itself; it cannot widen its own access.
7. **WebSocket Authentication:**
   - Authenticated prior to accepting subscriptions via `tao_session` cookie (strict `Origin` check) OR single-use 30 s ticket from `POST /api/v1/auth/ws-ticket`.
   - Long-lived Bearer tokens are **never** accepted in URL query parameters.
   - Revoking a session or token forcefully closes active WebSocket connections.
   - Channels need the scope of the matching REST read: `logs` → `logs:read`; `agents`, `agent:<id>`, `run:<id>` → `agents:read`; `overview`, `system.metrics` → `settings:read`; `audit` → admin role and `settings:control`.

---

## 3. Authorization (RBAC Matrix)

| Capability | `viewer` | `operator` | `admin` |
|------------|:--------:|:----------:|:-------:|
| View overview, metrics, agents, runs, messages, logs, tool catalog | Yes | Yes | Yes |
| View provider/plugin/MCP metadata (no secrets) | Yes | Yes | Yes |
| Create/edit agent config, start/stop/restart agent | No | Yes | Yes |
| Execute/cancel runs in Interactive Console | No | Yes | Yes |
| Test provider connectivity / sync MCP tools | No | Yes | Yes |
| Manage provider API keys (write/rotate/delete) | No | No | Yes |
| Delete/disable/enable agents & edit agent permissions | No | No | Yes |
| Discover/enable/disable/reload plugins & manage MCP servers | No | No | Yes |
| Create/revoke API tokens, change settings, read audit logs, backups | No | No | Yes |

All permission checks run inside **internal services** (defense in depth), never solely inside route decorators or frontend UI visibility.

---

## 4. Credential & Secret Management

- **Never in frontend:** Zero API keys, tokens, or secrets in TypeScript code, `localStorage`, `sessionStorage`, IndexedDB, JS-accessible cookies, or `VITE_*` env vars.
- **Vault Encryption:**
  - Algorithm: **AES-256-GCM** (via `cryptography` — Termux ships prebuilt `python-cryptography` package) or Fernet fallback if configured.
  - Unique random nonce per encryption operation; AAD binds ciphertext to `provider_id` to prevent ciphertext swapping across providers.
  - Master key source priority:
    1. `TERMUX_AI_OS_MASTER_KEY` environment variable (recommended).
    2. Key file at `$TERMUX_AI_OS_DATA_DIR/secrets/master.key` with strict POSIX mode `0600` (auto-generated on first run inside private Termux `$HOME`, never inside repo or `/sdcard`).
  - Supports `key_version` for future non-destructive master key rotation.
- **Storage separation:** Ciphertext lives in `provider_secrets`, separate from `provider_configs`.
- **Worker isolation:** Agent subprocesses **never** receive decrypted keys; all provider calls are brokered by the control plane.
- **Log & Error Redaction:** Centralized `security/redaction.py` scrubs known key prefixes (`sk-`, `AIza`, `sk-or-`, `tao_`, `Bearer ...`), Authorization headers, cookie values, and exact active secret strings before writing to DB logs, rotating JSONL files, WebSocket events, or API error payloads.

---

## 5. No Unrestricted Terminal & Execution Controls

- **Hard prohibition:** No endpoint, JSON-RPC method, WebSocket event, or built-in tool accepts arbitrary shell commands (`bash -c`, `sh -c`, `os.system`, `subprocess(..., shell=True)`).
- **Registered Tools Only:** Every tool call executes through `ToolRegistry` + `ToolExecutor`:
  - Strict JSON Schema validation of arguments before execution.
  - Global `enabled` check **and** explicit per-agent `agent_permissions` grant check (default-deny).
  - Enforced execution timeout (`timeout_sec`, default 30 s, max 300 s).
  - Output byte limit (`max_output_bytes`, default 64 KB) with clean truncation.
  - Cooperative cancellation tied to parent `run_id`.
- **Built-in Tools Allowlist (M7):** Safe read/write scoped strictly to the agent's own workspace directory (`workspace.list_files`, `workspace.read_file`, `workspace.write_file`, `workspace.search_text`, `time.now`), never arbitrary OS files or shell.

---

## 6. Path Traversal & File Access Restrictions

`security/path_guard.py` protects workspace files, plugin loading, and SPA static serving:
1. Resolve target path with `Path.resolve(strict=False)`.
2. Reject null bytes, Windows drive/UNC prefixes, and `..` escape attempts.
3. Verify `target.is_relative_to(allowed_root.resolve())`.
4. Reject symlinks whose resolved target escapes `allowed_root`.
5. Enforce max file read/write size (e.g., 1 MB default for workspace tools).
6. For SPA fallback serving, verify resolved file resides strictly inside `frontend/dist/` and never intercept `/api/*`.

---

## 7. SSRF & Unsafe URL Protection

`security/url_guard.py` validates every provider `base_url` and HTTP MCP server URL before persistence **and** again before opening a socket (to prevent DNS rebinding):
1. Permit only `https://` for remote hosts (explicit allowlist exception: `http://127.0.0.1` / `http://[::1]` **only** when configuring future local `llamacpp` in M10 or an explicitly admin-approved loopback MCP server).
2. Block link-local (`169.254.0.0/16`, `fe80::/10`), cloud metadata IPs, multicast, unspecified (`0.0.0.0`), RFC1918 private LAN ranges, and carrier-grade NAT `100.64.0.0/10` (also Tailscale) by default unless explicitly permitted by an admin allowlist setting.
3. For addresses in `64:ff9b::/96` (NAT64, used by IPv6-only mobile networks), apply the same rules to the IPv4 address inside.
4. Outbound HTTP clients (providers, HTTP MCP, web research) use `guarded_transport`: it resolves the host at connect time, checks every address, and dials the checked IP, so DNS rebinding between validation and connect is refused. TLS still verifies the hostname. Requests sent through an environment proxy (`HTTPS_PROXY`) are resolved by the proxy and skip this connect-time check.
5. Disable HTTP redirects (or re-validate every redirect hop through `url_guard`).
6. Enforce connect/read timeouts and max response size caps.

---

## 8. SQL Injection Prevention

- 100% parameterized queries (`?` placeholders) inside `db/repositories/`.
- Dynamic `ORDER BY` / filter columns validated against strict Python `Literal` / allowlist dictionaries—never string-interpolated from user input.
- No multi-statement execution from dynamic inputs (`executescript` used only on static checked-in migration files).

---

## 9. MCP & Python Plugin Security Model

- **Default-disabled:** Discovered Python plugins and newly added MCP servers start with `enabled = 0`.
- **Integrity verification (plugins):** On discovery, a recursive SHA-256 hash of `manifest.json` and every non-cache file in the plugin directory (sorted by POSIX relative path) is recorded; symlinks escaping the plugin folder are rejected. Enabling requires explicit `admin` approval. Reload/load fails closed if any file changes without re-approval.
- **Explicit trust warning:** In-process Python plugins execute with control-plane Python privileges (true Python sandboxing is not feasible inside CPython). The Plugin Manager UI must display this clearly and only allow `admin` users to enable trusted local plugins.
- **MCP `stdio` hardening:**
  - Command must come from an explicit executable allowlist (`python`, `python3`, `node`; `python`/`python3` pinned to `sys.executable`, `node` resolved to an absolute path via `shutil.which`).
  - Executed with `shell=False`, explicit `args_json` array rejecting shell metacharacters, per-server `working_dir` under `data_dir/mcp/<server_id>`, and a fixed scrubbed environment (`PATH`, `SYSTEMROOT`, `WINDIR`, `TMP`, `TEMP`, `LANG`, `LC_ALL`, `PYTHONUTF8`). Variables named in `env_keys` are added for that server only; the app's own `TERMUX_AI_OS_*` names are refused. The guarantee for ADMIN-only stdio MCP servers is *no shell*, not *no arbitrary code* (`python -c` remains admin-trusted).
- **MCP `http` hardening:** Protected by `url_guard` SSRF checks, timeouts, and an 8 MiB reply cap.
- **Stored secrets:** MCP tokens, MCP variables, and web search keys are AES-256-GCM encrypted in `stored_secrets`. The row's purpose is part of the encryption, so a value cannot be moved to another row. The API returns only a masked hint.
- **Per-agent gating:** Even globally enabled plugin/MCP tools cannot be invoked by an agent unless explicitly granted in `agent_permissions`.
- **Inbound MCP Server (`POST /mcp`):** Disabled by default (`TERMUX_AI_OS_MCP_SERVER_ENABLED=false`). When enabled, exposes strictly read-only Tier 1 tools filtered by `Principal.role` and API token `scopes`, enforces `Origin` validation (DNS-rebinding defense), per-token rate limiting, strict argument schema validation (`additionalProperties: false`), timeout, `64 KiB` output cap, secret redaction, and audit logging. No shell commands, secrets, or mutations are exposed.
- **Interactive Console & Markdown Sanitization:** `ChatMarkdown.tsx` renders pure React elements with zero `dangerouslySetInnerHTML` / raw HTML execution; links permit `http://` and `https://` only (`javascript:`/`data:` rejected). Activity timelines persist only redacted operational summaries — never private chain-of-thought, system prompts, or raw tokens. Run retries reuse full `operator` + `runs:execute` + concurrency-cap + audit checks.
- **Public Web Research Tools (`backend/app/tools/builtins/research.py`):** All four tools (`web_search`, `web_fetch`, `research_search`, `github_search`) are strictly read-only (`web_research:read`, `low` risk), validate initial URLs and every manual redirect hop (max 3) through `url_guard` (`resolve_dns=True`, blocking loopback, RFC-1918 private, link-local/metadata, multicast, reserved IPs, embedded credentials, and non-`http(s)` schemes), cap streamed fetches at `512 KiB` and extracted text at `12,000` chars, reject binary content types, strip `<script>`/`<style>`/`<noscript>`/`<svg>`/`<template>`/`<iframe>`/`<head>`, refuse to bypass anti-bot/CAPTCHA challenges, enforce per-agent sliding-window rate limits, redact API keys/tokens in errors, and tag every response with `trust_level: untrusted_external_data` to mitigate prompt injection. See [WEB_RESEARCH_INTEGRATION.md](WEB_RESEARCH_INTEGRATION.md).

---

### Agent Delegation

`agent_delegate` works only between agents that an admin has granted it to, only inside a user-started run, and one level deep. The teammate uses its own permissions, so grant it only to agents that may share capabilities. Each delegated run is audited with its `parent_run_id`.

### Approval Before Tools

An agent can be told to ask before tools of a risk level or higher. Only an `operator` or a token with `approvals:decide` can answer; each answer is audited. No answer within 10 minutes, a cancelled run, or a restart all mean "not run". The input is shown with secrets redacted. New agents ask only if their template or creator says so, and an agent's own tools cannot change this setting. Tools that a person runs by hand on the agent page do not ask.

### Templates, Files, and Schedules

Imported files are validated like any other request, contain no secrets, and cannot grant tools without the `admin` role. File access stays inside the agent's folder, refuses links out of it, and downloads are always sent as attachments. A scheduled task has the same permissions and limits as a typed one.

### System Agent (Control Center)

- **Who:** only a signed-in administrator. Every service that takes an agent ID checks this through `services/agent_access.py`; others get "not found". This includes logs, approvals, and live events.
- **Whose rights:** its tools run as the person who asked. The executor reads that person's session and role again before every call, so signing out or losing the role stops the next one. Audit entries name the person. Schedules and other agents cannot start it.
- **Which tools:** the `system.*` tools belong to it alone. The executor refuses them for any other agent, even with a grant in the database. They read or propose; none of them changes anything.
- **Changes:** a proposal is checked and stored with its exact values. Only a signed-in administrator can approve it, in the app and with a CSRF token; no tool can. The server then applies the stored values once, through the usual services, with that administrator's rights. It refuses when the target changed in the meantime. Interrupted changes are looked at, never repeated. Proposing, approving, refusing, and undoing are in the audit log.
- **Never proposed:** changes to the system agent or its tools, keys, provider addresses and headers, users, API tokens, backups, deleting agents, and turning on plugins, MCP servers, or skills. New access is always named first on the card.
- **Secrets:** results leave out keys, key hints, header options, MCP arguments and secrets, and addresses lose user names and query strings. Text that looks like a key or password is also removed from chats, memories, and instructions that it reads. This works by pattern (`security/redaction.py`), so an unusual format can slip through.
- **Untrusted text:** every result is labelled as data. A model can still be misled by such text. The worst result is a wrong proposal, so read the card before you approve.
- **Leaves the device:** what it reads goes to the chosen provider. The page says so before it is turned on. A provider that runs on the device keeps everything there.

### Agent Skills

Skills are instruction text and are never executed. They start disabled, need `admin` approval of an exact SHA-256 fingerprint, are re-checked on every load, and grant no tool permission except the read-only `skill_load`. See [AGENT_SKILLS.md](AGENT_SKILLS.md).

---

## 10. HTTP Security Headers & Transport Defaults

- **Default bind:** `127.0.0.1:8000` (loopback only). Binding to `0.0.0.0` requires explicit opt-in flag (`TERMUX_AI_OS_ALLOW_NON_LOOPBACK=true`) and emits a prominent startup security warning.
- **Security headers middleware:**
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: no-referrer`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=()`
  - `Content-Security-Policy`: strict `default-src 'self'`; `script-src 'self'`; `connect-src 'self' ws: wss:` (no `unsafe-eval`, no external CDNs)
  - `Strict-Transport-Security`: enabled automatically when served behind HTTPS config.
- **CORS:** Disabled by default (same-origin serving via FastAPI). Explicit dev-only allowlist for Vite dev server (`http://127.0.0.1:5173`, `http://localhost:5173`).
- **Remote access guidance:** Recommend private mesh VPN (e.g., Tailscale/WireGuard) or TLS reverse proxy rather than exposing raw HTTP to public Wi-Fi/cellular networks.

---

## 11. Threat Summary Table

| Threat | Mitigation | Verification |
|--------|-----------|--------------|
| Credential theft via browser/XSS/logs | Backend-only vault, `HttpOnly` cookie, CSP, redaction filter, worker isolation | Security tests checking responses/logs/DOM storage |
| Arbitrary command execution | No shell APIs, registered tools only, `shell=False`, strict `argv` allowlist | Negative tests attempting shell payloads |
| Path traversal (`../../etc/passwd`) | `path_guard` canonical resolution + symlink escape check | Unit + integration traversal tests |
| SSRF against metadata/LAN services | `url_guard` scheme/IP/redirect validation | SSRF unit tests with blocked IP matrix |
| SQL injection | Parameterized queries + column allowlists | Static review + fuzz tests on query params |
| Unauthorized WebSocket eavesdropping | Cookie+Origin or single-use ticket, close code `4401`, RBAC channels | WS auth & revoked-session tests |
| Plugin tampering | SHA-256 hash check & fail-closed load | Tampered-plugin test case |
| DoS / OOM on Android phone | Body caps, batch cap (20 RPC), WS queue caps, agent cap, log rotation | Load/limit integration tests |
| Secret exposure in repo/Git | `.env` protected, keys outside repo in `$DATA_DIR`, secret scanning rule | `.gitignore` + reviewer check |
| Custom provider header injection / override | `sanitize_custom_headers()` strips `authorization`, `x-api-key`, `x-goog-api-key`, `host`, `cookie`, hop-by-hop headers, and CRLF | Unit + API tests |
| Custom provider loopback SSRF | `allow_loopback_http` defaults to `false` for `custom`; plaintext loopback HTTP requires explicit per-provider opt-in | Unit test (`test_new_providers.py`) |
| OpenCode shell/reasoning exposure | Adapter never calls `/session/{id}/shell`, isolates one `/session` per completion, and strips `reasoning` parts | Unit test (`test_new_providers.py`) |
| Disabled provider execution | Both `complete_with_provider()` and `stream_with_provider()` enforce `PROVIDER_DISABLED` server-side | Integration test (`test_new_providers.py`) |
| Agent memory prompt injection & secret leakage | Retrieved memory and chat summaries wrapped in `trust="untrusted_data"` tags with injection marker filtering and sent with the user's message, never as a system message; memory text goes to the provider's embeddings endpoint only when an operator sets `memory.embedding_model`; `sanitize_memory_content()` redacts tokens and auto-extraction skips secrets | Unit + API tests (`test_agent_core*.py`) |
| Profile privilege escalation | Execution profiles are config templates only and never modify `agent_permissions` | Integration test (`test_agent_core_api.py`) |
