# Termux AI OS — Testing & Verification Strategy

> **Status:** Milestone M0 (Verification Baseline)  
> **Mandate:** Enforces `AGENTS.md` Section 6 — meaningful tests, real execution of lint/type/test/build checks, and zero fabricated pass claims.

> **Process:** How to choose, plan, and prove tests is in [QA_ENGINEERING.md](QA_ENGINEERING.md).

---

## 1. Testing Pyramid & Toolchain

| Layer | Tooling | Location | Purpose |
|-------|---------|----------|---------|
| **Backend Unit** | `pytest`, `pytest-asyncio` | `backend/tests/unit/` | Pure domain logic, services, security primitives, adapters, IPC framing, state machine |
| **Backend Integration** | `pytest` + `httpx.AsyncClient` + temp SQLite | `backend/tests/integration/` | REST/JSON-RPC parity, DB migrations, supervisor subprocess lifecycle, WS streaming, MCP/plugin flows |
| **Security Tests** | `pytest` | `backend/tests/unit/`, `backend/tests/integration/` | Auth bypass, RBAC matrix, CSRF, SSRF, path traversal, SQLi params, secret redaction, worker isolation, WS auth |
| **Backend Static Checks** | `ruff` (lint/format), `mypy` (strict types) | `backend/` | Code quality, typing discipline |
| **Frontend Unit / Component** | `Vitest`, React Testing Library, `jsdom` | `frontend/src/**/*.test.tsx` | All 4 UI states (`loading`, `empty`, `success`, `error`), forms, auth guards, WS client reconnect |
| **Frontend Static & Build** | `eslint`, `tsc --noEmit`, `vite build` | `frontend/` | TypeScript strictness, lint rules, production bundle integrity |
| **Termux Smoke / E2E** | Manual + script checklist (M9) | `scripts/termux/` | Real Android/Termux installation, wake-lock recovery, memory budget, mobile Chrome usability |

---

## 2. Core Test Suites by Area

### 2.1 Database & Migrations
- Clean bootstrap migration from empty SQLite DB creates all 18 tables, constraints, and indexes.
- Re-running migrator is idempotent; tampered migration checksum raises error.
- Foreign key cascade rules (`ON DELETE CASCADE`, `ON DELETE SET NULL`) behave as specified.
- Concurrent write stress test confirms write lock + WAL mode avoid `database is locked`.
- Online backup creates a readable DB passing `PRAGMA integrity_check`.

### 2.2 Security & Access Control
- **Auth & Sessions:** Unauthenticated calls fail `401` / `-32001`; setup endpoint locked after bootstrap or wrong token; login lockout triggers after 5 failures; logout/revocation invalidates session immediately.
- **CSRF:** Cookie-authenticated mutations without/with invalid `X-CSRF-Token` fail `403`.
- **RBAC Matrix:** Table-driven test asserting every REST endpoint & JSON-RPC method against `viewer`, `operator`, and `admin`.
- **Secret Isolation:** Create provider secret -> assert plaintext never appears in REST responses, JSON-RPC results, WS events, `event_logs`, `audit_logs`, worker `environ`, or rotating log files.
- **Path Guard:** Test `../`, encoded traversal, null bytes, symlink escaping workspace, and SPA static fallback traversal attempts.
- **URL / SSRF Guard:** Test `file://`, `http://` remote, `127.0.0.1` (blocked unless allowed), `169.254.169.254`, `10.x`, `192.168.x`, `::1`, redirect-to-metadata.
- **SQL Injection:** Fuzz sort/filter/search parameters on `/agents`, `/logs`, `/audit`.
- **No Shell Execution:** Assert no registered tool/RPC method invokes `shell=True` or arbitrary commands.
- **WebSocket Security:** Missing/invalid auth closes `4401`; bad `Origin` rejected; `viewer` cannot subscribe to `audit`; long-lived Bearer token rejected in query string; revoked session drops active socket.

### 2.3 REST <-> JSON-RPC Parity
- For every shared operation (`agent.create`, `agent.list`, `agent.start`, `agent.stop`, `logs.query`, `settings.update`, etc.), verify REST and JSON-RPC return equivalent domain results and identical error codes (`VALIDATION_ERROR`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`).
- Verify JSON-RPC batch > 20 items is rejected.

### 2.4 Provider Gateway (Mocked — Zero Live API Spend in CI)
- Contract tests per adapter (`openai`, `gemini`, `openrouter`, `deepseek`) via `httpx.MockTransport`:
  - `list_models` normalization
  - `test_connection` success & latency reporting
  - `complete` text + tool call parsing + token usage
  - `stream` chunk assembly + cancellation + error mapping
  - Redacted error message when upstream echoes invalid key
  - Timeout and HTTP `429`/`5xx` handling

### 2.5 Agent Runtime & Process Supervisor
- Spawn real lightweight test worker subprocess -> verify `created -> starting -> running` transition and PID persisted.
- Verify worker environment contains **zero** secret env vars and `cwd` equals assigned workspace dir.
- Verify heartbeat tracking and missed-heartbeat crash detection.
- Verify restart policies (`never`, `on_failure`, `always`), exponential backoff timing (mocked clock), and transition to `error` after `max_restarts`.
- Verify graceful stop (`shutdown` -> `goodbye`) and kill escalation for unresponsive worker.
- Verify control-plane startup reconciliation marks stale PIDs `crashed`.
- Verify worker exits cleanly on `stdin` EOF (no orphan process).
- Verify broker enforces `agent_permissions` (default-deny) on `tool.invoke` and cancels active runs cleanly.

### 2.6 Plugins & MCP
- Plugin starts disabled; enabling requires `admin` and records SHA-256 hash.
- Modifying plugin file after approval causes load to fail closed.
- MCP `stdio` rejects non-allowlisted executables and shell metacharacters.
- MCP `http` rejects SSRF targets.
- Tool execution enforces JSON Schema validation, timeout, and `max_output_bytes` truncation.

### 2.7 Frontend (Vitest + RTL)
- Every feature view tested for **Loading**, **Empty**, **Success**, and **Error** (including retry button).
- Auth redirect and CSRF header attachment verified.
- WebSocket client tested for ticket acquisition, reconnect backoff, and subscription replay.
- Responsive sanity checks for narrow mobile viewport (360–414 px) and desktop viewport (1280+ px).
- Static check asserting no `localStorage`/`sessionStorage` references for secrets or `VITE_*KEY*` env usage.
- Interactive Console tests (`frontend/src/test/ConsolePage.test.tsx`): GFM Markdown rendering (headings, tables, task lists, nested lists), syntax-highlighted code block Copy, unsafe URL blocking (`javascript:`), raw HTML escaping, unclosed streaming code fences, `ActivityTimeline` expansion + replay-gap notice, 4 explicit states, prompt preservation on API error, Runs panel + Retry, and message search filter.
- Backend chat lifecycle & tool-calling tests (`backend/tests/integration/test_chat_runs.py`): versioned sequenced events, persisted `event_logs` (`category="run"`, `run_id` filter), `POST /agents/{id}/runs/{run_id}/retry`, terminal-state overwrite guard, startup orphan run reconciliation, and permission-checked automatic tool-calling loop.
- Web research tool tests (`backend/tests/unit/test_research_tools.py`): low-risk read-only definitions, DuckDuckGo parsing & anti-bot rejection, Tavily/Brave auth & recency, `web_fetch` SSRF/redirect/binary blocking & script stripping, arXiv XML & GitHub repo/release parsing, path-traversal regex guard, and per-agent rate limiting.
- Provider tool-call streaming tests (`backend/tests/unit/test_providers.py`): timeout/empty-error diagnostics plus Gemini (`functionCall` + `thoughtSignature`) and OpenAI streaming `tool_calls` assembly.

---

## 3. Verification Commands

```bash
# Backend (inside backend/ on Termux or Linux/macOS)
.venv/bin/python -m pytest
ruff check .
.venv/bin/python -m mypy app

# Frontend (inside frontend/ — bypasses missing /usr/bin/env on Termux)
node node_modules/eslint/bin/eslint.js --max-warnings=0 src
node node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build
```

> **Termux Setup:** See [TERMUX_SETUP.md](TERMUX_SETUP.md) for installing `pytest`, `pytest-asyncio`, and `mypy` inside `backend/.venv` and native `ruff` via `pkg install -y ruff`.

---

## 4. Android / Termux Verification Checklist (Milestone M9)

1. Fresh Termux setup succeeds via `scripts/termux/install.sh` with no unexpected compiler failures.
2. FastAPI serves built `frontend/dist/` over `127.0.0.1:8000` with no Node.js process running on Android.
3. First-run bootstrap, login, provider key encryption (with `0600` key file or env var), and agent creation work end-to-end.
4. Idle RSS memory footprint of control plane + 2 active agent workers stays within target mobile budget (measured & recorded honestly).
5. Stopping/killing FastAPI cleanly terminates orphaned workers (EOF detection) and recovers `desired_state` on relaunch.
6. Mobile Chrome UI is usable with touch targets and no horizontal overflow at 360 px width.
7. Optional `termux-wake-lock` behavior verified and documented.

---

## 5. CI / Review Gate Rules

Before marking any milestone complete:
1. Run all applicable lint, type check, test, and build commands and record exact results.
2. Run independent code review (`.opencode/agents/reviewer.md`) and security audit (`.opencode/agents/security-reviewer.md`) on non-trivial milestones (mandatory before M2, M5, M7, M8, M9 sign-off).
3. Clearly report any skipped check, missing dependency, or hardware-untested item under **Unresolved Issues**.

---

## Latest Verification Snapshot (2026-12-21 — OpenCode & Custom Providers)

- **Backend `pytest`:** `82 passed, 1 skipped` (includes `tests/unit/test_new_providers.py` and updated `tests/unit/test_migrations.py` covering `AnthropicAdapter`, `OpenCodeAdapter`, `CustomProviderAdapter`, header sanitization, loopback HTTP opt-in, disabled-provider enforcement, `verify_inference`, and migration `0002_opencode_custom_providers`).
- **Backend `ruff check .`:** Passed (`All checks passed!`).
- **Backend `mypy app`:** Passed (`Success: no issues found in 104 source files`).
- **Frontend `eslint --max-warnings=0 src`:** Passed.
- **Frontend `tsc -p tsconfig.app.json --noEmit`:** Passed.
- **Frontend `vitest`:** `7 passed (7)` files, `28 passed (28)` tests (includes `src/test/ProvidersPage.test.tsx`).
- **Frontend `vite build`:** Passed (`dist/assets/index-DkP-pFAl.js`).
- **Unverified live integrations:** `opencode` is not installed on this Termux host, so `OpenCodeAdapter` was verified with `httpx.MockTransport` only. No live Custom Provider endpoint was configured during this run.

---

## Latest Verification Snapshot (2026-12-21 — Agent Core Infrastructure & TTS)

- **Backend `pytest`:** `87 passed, 1 skipped` (**0 warnings**; includes `tests/unit/test_agent_core.py`, `tests/integration/test_agent_core_api.py`, and updated `test_migrations.py` / `test_realtime.py` / `test_new_providers.py`).
- **Backend `ruff check .`:** Passed (`All checks passed!`).
- **Backend `mypy app`:** Passed (`Success: no issues found in 113 source files`).
- **Frontend `eslint --max-warnings=0 src`:** Passed.
- **Frontend `tsc -p tsconfig.app.json --noEmit`:** Passed.
- **Frontend `vitest`:** `9 passed (9)` files, `33 passed (33)` tests (**0 warnings**; includes `AgentCore.test.tsx` and `TtsAutoRead.test.tsx`).
- **Frontend `vite build`:** Passed (`dist/assets/index-B2xYVTNd.js`).

---

## Latest Verification Snapshot (2026-12-21 — AI Agent Control Center)

- **Backend `pytest`:** `88 passed, 1 skipped` (**0 warnings**; includes `workforce-stats` and `parallel_tools` read-only batch tests).
- **Backend `ruff check .` / `mypy app`:** Passed (`All checks passed!`, 114 source files).
- **Live Gemini verification:** `Gemini` probe passed (`984 ms`) and `Global AI Research Intelligence Agent` completed a live research run (`10139 ms`, `13448` tokens, episodic memory saved) with `workspace.write_file` revoked.
