# Termux AI OS — Interactive Console Architecture Assessment

> **Status:** Updated with **UI/UX Redesign Assessment (2026-12-21)**  
> **Workflow:** `.agents/workflow/impliment-feature.md` (note: `.agent/workflow/feature-impliment` does not exist in this repository)

## Redesign Assessment (2026-12-21)

### Visual & Ergonomic Problems Identified in Current Console
1. **Triple stacked header chrome (~220 px on mobile):** `AppShell` `.topbar` (title + subtitle + `Live` badge + theme toggle) stacked above `ConsolePage` `.chat-header` (native `<select>` + 3 status badges + 3 icon buttons) severely shrinks visible chat height on 360–430 px Android screens.
2. **Contradictory / redundant status badges:** Displaying agent lifecycle (`Stopped`/`Stopping`), run status (`Run: completed`), and socket status (`WS: connected`) simultaneously duplicates the `AppShell` `Live` indicator and confuses users.
3. **Over-prominent technical metadata:** `Model: ... · Latency: ... · Tokens: ... · Run: ...` sits permanently above the conversation canvas.
4. **Heavy card framing around messages:** Every assistant response sits inside a grey bordered dashboard box (`background: var(--fill-2)`, `border: 0.5px solid var(--separator)`) with loud uppercase agent labels and oversized bordered `Copy` buttons.
5. **Detached composer & verbose hints:** The multiline `<textarea>` and `Send` button sit separately below a bordered message frame with permanent hint text crowding mobile viewports.
6. **Raw `role="tool"` display:** Persisted tool results from the automatic tool-calling loop rendered as raw JSON paragraphs instead of collapsible `ToolActivityCard` rows.

### Proposed Component-Level Redesign Plan
- **Preserve all backend APIs, WebSocket streaming, persistence, tool execution, cancellation, and retry contracts.** Zero backend changes required.
- **New focused components under `frontend/src/features/console/`:**
  - `AgentSelector.tsx` — compact avatar + name + status dot popover selector (replaces large native `<select>`).
  - `ConsoleToolbar.tsx` — single compact row combining `AgentSelector`, single non-contradictory `RunStatus` chip (shown only when meaningful), `Details` toggle, Search, History, and Refresh icon buttons.
  - `RunDetails.tsx` — collapsible metadata panel (model, provider, latency, tokens, run ID, timestamps, error diagnostics).
  - `ChatMessage.tsx` — conversational canvas (`UserMessage` compact right-aligned bubble; `AssistantMessage` open left-aligned prose; `role="tool"` rendered via `ToolActivityCard`; subtle hover/touch action row).
  - `ChatComposer.tsx` — unified rounded pill composer with auto-growing `<textarea>`, integrated circular Send/Stop button, error preservation, and Android `visualViewport` keyboard resilience.
- **Refinements:**
  - `AppShell.tsx`: console-specific compact chrome mode (`activeNavId === "console"`) hiding redundant subtitle on mobile and reclaiming vertical screen height; refined compact bottom navigation bar with safe-area inset spacing.
  - `ActivityTimeline.tsx`: lightweight hairline disclosure row collapsed by default, auto-showing live backend events without noisy card chrome.
  - `index.css`: cohesive chat surface/bubble/composer tokens with ≥ 4.5:1 light/dark contrast, system fonts only, `prefers-reduced-motion` and `prefers-reduced-transparency` preserved.

---

> **Phase:** 1 & 2 (Assessment & Technical Design)  
> **Date:** 2026-12-21  
> **Status:** Complete — baseline verified against live repository source.

---

## 1. Existing Frontend Architecture

- **Stack:** React 19, TypeScript (strict), Vite 6, Vitest + React Testing Library (`jsdom`). No external Markdown, syntax highlighting, or state-management libraries are installed (`package.json` dependencies: `react`, `react-dom` only).
- **Routing & Shell:** Hash/path router (`hooks/useRouter.ts`), `AuthProvider` (`features/auth/AuthContext.tsx`), `WebSocketProvider` (`hooks/useWebSocket.tsx`), responsive `AppShell` (`components/layout/AppShell.tsx`) with desktop sidebar + mobile bottom tab bar (`< 900 px`).
- **Styling:** Single design-token stylesheet (`frontend/src/index.css`) with light/dark CSS custom properties (`--bg-grouped`, `--bg-cell`, `--label`, `--label-2`, `--accent*`, `--ok-*`, `--warning-*`, `--error-*`, `--separator`), `prefers-color-scheme`, `prefers-reduced-motion`, and `prefers-reduced-transparency`. System font stacks only (no CDN fonts).
- **API & Realtime Layer:**
  - `api/http.ts`: Fetch wrapper with `credentials: "same-origin"`, double-submit `X-CSRF-Token`, typed `ApiRequestError`.
  - `api/ws.ts`: `RealtimeClient` acquiring single-use ticket via `POST /api/v1/auth/ws-ticket`, connecting to `/api/v1/ws?ticket=...`, ref-counted channel subscriptions, 25 s `ping` heartbeat, exponential backoff reconnect (1 s–15 s cap).
  - `api/modules/controlPlane.ts`: `runsApi` (`create`, `list`, `cancel`, `messages`) and `agentsApi`.
- **Current Console Implementation (`features/console/ConsolePage.tsx`):**
  - Displays agent `<select>`, status badges, raw `<p className="console-msg-body">` messages, flat tool banners, and a single-line `<input type="text">` composer.
  - Note: An initial pass immediately preceding this expanded spec added 5 icons to `components/ui/Icons.tsx` and preliminary drafts of `ChatMarkdown.tsx` and `ToolActivityCard.tsx` (not yet wired into `ConsolePage.tsx`). These will be upgraded to full GFM + syntax highlighting + activity timeline in Phase 4.

---

## 2. Existing Backend Architecture

- **Stack:** Python 3.11+ (Termux runtime: 3.14), FastAPI, Pydantic v2, SQLite (WAL mode, `foreign_keys = ON`, `RLock` write serialization), `httpx`.
- **Single Service Layer:** REST (`/api/v1/*`), JSON-RPC 2.0 (`/api/v1/rpc`), WebSocket (`/api/v1/ws`), and opt-in inbound MCP (`POST /mcp`) all delegate to `backend/app/services/`.
- **Agent Execution & Orchestration (`services/run_service.py`):**
  - `POST /api/v1/agents/{agent_id}/runs` returns `202 Accepted` with `RunResponse` (`status="queued"`), persists the user message in `agent_messages`, records an audit row, and schedules `asyncio.create_task(self._execute_run(...))` inside the FastAPI control-plane process.
  - **Important architectural fact:** Although `runtime/supervisor.py` spawns isolated `python -m app.runtime.worker` subprocesses for lifecycle/heartbeat monitoring, LLM streaming runs currently execute **in-process** in `RunService` rather than inside the worker subprocess, and **no automatic LLM tool-calling loop** is wired into `_execute_run` (tools are executed explicitly via `POST /api/v1/agents/{agent_id}/tools/invoke` or JSON-RPC `tool.invoke`).
  - `_execute_run` builds `[system_prompt?, user_input_text]` (single-turn per run — does not inject prior conversation history).
- **Provider Gateway (`providers/`):** Adapter-based (`openai`, `gemini`, `openrouter`, `deepseek`; `llamacpp` stubbed for M10). Active adapters implement async `stream(...)` yielding `StreamChunk` (`text_delta`, `usage`, `error`, `done`).
- **Outbound MCP & Tools:** `mcp/client.py`, `mcp/manager.py`, `tools/executor.py`, and built-in workspace tools (`workspace.*`, `time.now`) emit `run.tool_call` and `run.tool_result` events on `EventBus` when invoked via `ToolExecutor`.
- **WebSocket & EventBus (`events/bus.py`, `api/ws/gateway.py`):**
  - Bounded in-process `asyncio.Queue(maxsize=256)` per subscriber; slow consumers close with `4408`.
  - Envelope: `{id, type, channel, timestamp, payload}`.
  - Auth: `tao_session` cookie (+ `Origin` check) OR single-use ticket re-validated via `is_principal_still_active`. Non-admins cannot subscribe to `audit`.

---

## 3. Existing Persistence Strategy (`0001_initial.sql`)

- **`agent_runs`:** `id`, `agent_id`, `process_id`, `initiated_by`, `status` (`queued|running|completed|failed|cancelled|timed_out`), `input_text`, `output_text`, `provider_type`, `model`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `latency_ms`, `error_code`, `error_message`, `cancel_requested`, `created_at`, `started_at`, `completed_at`.
- **`agent_messages`:** `id`, `agent_id`, `run_id`, `role` (`system|user|assistant|tool`), `content`, `tool_name`, `tool_call_id`, `metadata_json`, `created_at`.
- **`event_logs`:** `id`, `level`, `category`, `agent_id`, `run_id`, `source`, `message`, `payload_json`, `created_at` (already supports `run_id` foreign key — **no DB migration required** to persist run lifecycle activity!).

---

## 4. Identified Limitations & Architectural Gaps

### Backend Gaps
1. **No versioned event metadata or per-run `sequence`:** `DomainEvent` lacks `version` and monotonic `sequence`, making duplicate suppression and out-of-order detection unreliable on clients.
2. **Missing real execution phase events:** `create_run()` does not emit `run.queued`; `cancel_run()` does not emit `run.cancel_requested`; `_execute_run()` does not emit truthful stage transitions (`initializing`, `connecting_provider`, `generating_response`, `saving`).
3. **No run activity persistence:** Discrete lifecycle events are broadcast only to in-memory `EventBus` and lost on page refresh or reconnect.
4. **No run timeout enforcement:** A hung upstream stream can hold a run in `running` indefinitely (never reaching `timed_out`).
5. **No startup orphan reconciliation for runs:** If FastAPI receives `SIGKILL` (e.g., Android LMK), `queued`/`running` rows remain stuck permanently, jamming `max_concurrent_runs`.
6. **Terminal-state overwrite race:** `RunRepository.complete_run()` lacks `AND status IN ('queued', 'running')`, allowing late/duplicate completion writes to overwrite terminal state.
7. **No `retry` endpoint:** Failed/cancelled/timed-out runs have no backend `POST /agents/{id}/runs/{run_id}/retry` operation.
8. **Empty-response handling:** Completed empty streams (`""`) persist silently with no explicit status indicator.
9. **No `run_id` filter in `query_logs` / `GET /agents/{id}/logs`:** Existing `event_logs.run_id` column cannot be queried by `run_id` yet.

### Frontend Gaps
1. **Raw Markdown display:** Assistant responses render in `<p>` tags with no GFM formatting, tables, task lists, headings, blockquotes, links, or syntax-highlighted code blocks with Copy buttons.
2. **No truthful activity UI or timeline:** No compact live status bar or expandable persisted activity timeline; no distinction between `queued`, `initializing`, `connecting_provider`, `generating_response`, `saving`, `cancel_requested`, `timed_out`, `completed`, `failed`, and `cancelled`.
3. **No WebSocket reconnection robustness:** `RealtimeClient` retries infinitely even on `4401` (expired auth), does not listen for `online`/`offline` events, lacks duplicate event-ID suppression, and exposes no `onReconnect` hook to resync authoritative run/message state.
4. **Console state & error bugs:**
   - Switching to an agent with 0 runs leaves stale `activeRun`, `runDurationMs`, and `runTokens` visible.
   - `loadHistory()` has no error handling or `ErrorState` retry.
   - `handleSend()` clears `prompt` before `runsApi.create()` resolves, losing user text on failure.
   - `streamText` disappears before `loadHistory()` completes when a run terminates.
   - No terminal-state / sequence guard against stale or duplicate WS events.
5. **Composer & UX gaps:** Single-line `<input>` instead of multiline auto-growing `<textarea>` (`Enter` send, `Shift+Enter` newline); no auto-scroll / jump-to-latest control; no message timestamps, Copy message button, Retry button, conversation search, or collapsible Runs history panel.
6. **Accessibility gaps:** Streaming tokens were inside `aria-live="polite"` directly on the entire message list (would spam screen readers on every chunk).

---

## 5. Proposed Implementation Approach (Phases 3–8)

### Zero-New-Dependency Strategy
- **No new npm or Python dependencies** are required. Building a pure-React, AST/block-based GFM Markdown parser + tokenizer syntax highlighter (`ChatMarkdown.tsx`, `codeHighlight.tsx`) keeps the Termux bundle tiny, avoids `dangerouslySetInnerHTML`, complies with strict CSP, and guarantees deterministic streaming behavior for incomplete fences/tables/delimiters.

### Phase 3 — Backend (`app/events/`, `app/db/repositories/`, `app/services/`, `app/api/rest/`, `app/main.py`)
1. Extend `DomainEvent` / `EventBus.publish()` with backward-compatible optional `version: int = 1` and `sequence: int | None = None` fields (preserving `{id, type, channel, timestamp, payload}`).
2. Harden `RunRepository.complete_run()` with `AND status IN ('queued', 'running')` guard and add `reconcile_orphaned_runs()` helper.
3. Add optional `run_id` filter to `SystemRepository.query_logs`, `SystemService.query_logs`, and `GET /api/v1/agents/{agent_id}/logs` (`?run_id=...`).
4. Upgrade `RunService`:
   - Monotonic per-run `sequence` counter.
   - Real milestone events (`run.queued`, `run.status` for `initializing`, `connecting_provider`, `generating_response`, `saving`; `run.cancel_requested`, `run.completed`, `run.failed`, `run.cancelled`, `run.timed_out`).
   - Persist discrete (non-token) lifecycle events to `event_logs` (`category="run"`, redacted).
   - Enforce run timeout (`asyncio.wait_for`, default `120s`, configurable via `agent.parameters.run_timeout_sec` bounded `5..1800s`).
   - Add terminal-state guard (no reverting terminal run on late/duplicate events).
   - Add `retry_run()` (`POST /api/v1/agents/{agent_id}/runs/{run_id}/retry`) reusing `create_run()` safety checks (role, scope, cap, audit).
   - Add `reconcile_orphaned_runs()` called in `main.py` lifespan.
   - Preserve exact response schema backward compatibility (no breaking changes, no DB migration required!).

### Phase 4–5 — Frontend (`frontend/src/`)
1. Harden `api/ws.ts`: bounded retry cap (max 10 attempts with jitter), stop on close code `4401`, browser `online`/`offline` listeners, bounded duplicate event-ID suppression, `onReconnect` callback.
2. Expand `api/modules/controlPlane.ts`: add `runsApi.retry`, `runsApi.activityLogs` (reusing `/agents/{id}/logs?run_id=...&category=run`), and optional `metadata` on `BackendMessage`.
3. Build modular chat components under `features/console/`:
   - `codeHighlight.tsx`: lightweight safe tokenizer highlighter (Python, JS/TS, JSON, Bash/Shell, SQL, CSS, HTML, YAML/TOML).
   - `ChatMarkdown.tsx`: full GFM Markdown (H1–H6, bold, italic, strikethrough, ordered/unordered/nested/task lists, tables, blockquotes, `<hr>`, inline code, fenced code blocks with language badge + syntax highlight + Copy button, safe `http(s)` links, escaped chars, streaming incomplete fences/tables/delimiters, zero `dangerouslySetInnerHTML`).
   - `ToolActivityCard.tsx`: collapsible tool call/result disclosure card with duration and formatted JSON.
   - `ActivityTimeline.tsx`: compact live status indicator (honest backend status + spinner/icon) and expandable persisted activity timeline (timestamp, stage, duration, tool name, status, safe error details).
   - `RunsPanel.tsx`: collapsible run history panel (status, prompt snippet, latency, tokens, Retry/Select actions).
   - `ConsolePage.tsx`: complete upgraded chat workspace with sticky header, search filter, 4 explicit states, smart auto-scroll + Jump-to-latest pill, safe Markdown bubbles with copy & timestamps, live streaming cursor (separate `aria-live` status announcement without token spam), multiline auto-growing composer (`Enter` send / `Shift+Enter` newline / input preserved on error / Stop button / Retry button), and mobile-first responsive CSS (`360px` to `1280px+`).

### Phase 6 — Tests & Verification
- Backend unit + integration tests (`backend/tests/integration/test_chat_runs.py`): run via Python asyncio harness in Termux (since `pytest` is not installed in `backend/.venv`; exact `pytest` command documented).
- Frontend Vitest tests (`frontend/src/test/ConsolePage.test.tsx`): Markdown/GFM/tables/code highlighting/copy/unsafe link blocking/streaming partial fences, activity timeline, terminal-state protection, composer validation/keyboard/error preservation, cancel/retry, WS reconnect/dedup, 4 UI states.
- Run ESLint, `tsc`, Vitest, and `vite build`.

### Phase 7–8 — Documentation & Final Review
- Update `docs/CHAT_INTERFACE.md`, `docs/AGENT_LIFECYCLE.md`, `docs/API_SPECIFICATION.md`, `docs/WEBSOCKET_EVENTS.md`, `docs/DATABASE_DESIGN.md`, `docs/SECURITY_DESIGN.md`, `docs/TESTING_STRATEGY.md`, `README.md`, `CHANGELOG.md`, `docs/CHAT_INTERFACE_CHANGELOG.md`, and `docs/CHAT_INTERFACE_IMPLEMENTATION_REPORT.md`.

---

## 6. Backward Compatibility & Security Risks

- **Zero breaking API/DB changes:** Existing REST routes, JSON-RPC methods, WS envelope keys, and SQLite schema (`0001_initial.sql`) stay 100% intact. Existing `agent_runs` and `agent_messages` data are untouched.
- **No XSS / unsafe HTML:** Raw HTML inside assistant messages is rendered as escaped text; links allow `http://` and `https://` only (`javascript:`/`data:` rejected). Zero `dangerouslySetInnerHTML`.
- **No leaked secrets or private reasoning:** All persisted logs and emitted events pass through `redact_text` / `redact_mapping`. Only concise operational status summaries are emitted (no internal system prompts or chain-of-thought).
- **Single-user / Termux constraints:** `agent_runs` remain in-process inside FastAPI (explicitly documented as a known limitation until worker IPC run brokering is implemented). Non-streaming fallback is honestly represented if a provider emits no deltas.
- **Event replay boundary:** Discrete lifecycle events persist in `event_logs`; individual streaming tokens are not persisted (reconnecting after a run completes restores the final persisted message; reconnecting mid-run restores activity logs and authoritative run state).
