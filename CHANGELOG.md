# Changelog

## Unreleased — Token and Address Checks (2026-12-26)

### Before you update
- **API tokens now get only what their scopes allow.** A token can no longer create a token with more scopes than it has, and live updates (WebSocket channels) need the same scopes as the matching pages. Give a token `agents:read`, `logs:read` or `settings:read` if its live view stays empty.
- **Addresses in `100.64.0.0/10` count as private** (carrier-grade NAT, Tailscale). To use a provider or MCP server there, allow private addresses, as for a LAN address.

### Fixed
- Outbound requests check the address at connect time, so a name that changes its address after the check cannot reach a private one.

## Unreleased — AI Office HQ (2026-12-28)

### Changed
- The **AI Workforce Office** on the Overview page is now the **AI Office HQ**: every agent works in a room of its own, with a tool room, an AI provider room, and an approval desk. It shows live run events, tool calls, model requests, hand-offs, and waiting approvals. Approvals are still answered in the banner only.
- The Overview page refreshes its numbers when a run starts or ends, no longer on every streamed token, and without a loading flash.

### Known limits
- Departments follow from an agent's name and description, because the registry does not store one.
- The backend reports no provider fallback, no tokens or latency per provider, and no messages between agents besides delegation, so the office does not show them.

## Unreleased — Agent Answers and Teamwork (2026-12-28)

### Fixed
- A blank model answer is asked for once more with more output room. If it stays blank, the run fails with `EMPTY_RESPONSE` instead of showing "completed" with no text.
- One broken tool no longer ends a run that can still use its other tools.
- A request that ended without an answer is marked as closed in the chat history, so the agent does not carry it out during a later request.
- The QuantumHare specialists hold `agent_delegate`, so the orchestrator can reach them, and every team member may use 4096 output tokens.

### Added
- `scripts/quantumhare/import_team.py --update` brings existing team agents up to date without deleting them.

## Unreleased — Mobile Networks (2026-12-24)

### Fixed
- Adding or using a provider, MCP server, or web tool no longer fails with "URL resolves to a blocked non-routable or metadata address" on mobile networks that translate IPv4 addresses (NAT64). Private and unsafe addresses stay blocked, also in translated form.

## Unreleased — NVIDIA Provider (2026-12-24)

### Added
- **NVIDIA** as a provider type (`0011_nvidia_provider.sql`), with its address filled in. Your providers, keys, and agents are kept.
- Its connection test also checks the key, because NVIDIA lists its models even for a wrong key.
- NVIDIA keys (`nvapi-…`) are removed from logs, errors, and memories, like other keys.

## Unreleased — Control Center, Changes with Approval (2026-12-24)

### Before you update
- **Approve the guide `termux-ai-os-system` once more** on the Skills page. Its text changed.

### Added
- **The Control Center can propose changes (`0010_system_actions.sql`):** create, change, test, start, and stop agents, choose their tools and skills, and change providers, tools, memories, and settings. A card shows each value before and after. Nothing changes until an administrator approves it.
- **Changes** in the Control toolbar: what was proposed, how it ended, and Undo for most of it.
- `/api/v1/control/actions` and `control.action.*`.
- An approved test task can run on an agent that is not started yet.

## Unreleased — Control Center, Read Only (2026-12-24)

### Added
- **Control Center (`/control`, `0009_system_agent.sql`):** a built-in agent that explains the app and finds the cause of problems. It can only read. Only signed-in administrators can see or use it; API tokens cannot. Turn it on by choosing a provider and model. What it reads is sent to that provider.
- Eight `system.*` read tools that no other agent can be given, and the bundled skill `termux-ai-os-system`. The skill needs your approval on the Skills page.
- `GET` and `PUT /api/v1/control`, and `control.get` and `control.configure`.

### Changed
- On phones, Control takes the place of Workflows in the bottom bar. Workflows is under More.
- Buttons in Console and Control are at least 44 px on phones.

### Fixed
- Console showed each tool step twice after an answer.

## Unreleased — Agent Setup (2026-12-24)

### Before you update
- **Start your agents once.** Only a started agent takes tasks. Agents that were never started answered before; they now ask to be started.
- **Enter MCP tokens once more.** They used to be lost at every restart and are now stored encrypted.
- Agents with the "No Memory" choice or memory turned off no longer use memories.

### Added
- Approval before risky tools, token limits per run, per day, and for all agents, and a Schedules, Files, and Reuse section on each agent (`0008_templates_schedules.sql`).
- Own templates, Copy, Export, and Import. Templates also bring tools, skills, plugins, MCP servers, and teammates.
- `scripts/termux/upgrade.sh` builds the dashboard on the device. Use `--no-build` to keep a copied `frontend/dist`.
- Every agent setting is on screen, both in Create Agent and on the agent page.
- Web search provider and keys in Settings; variables for stdio MCP servers; global tool settings; a choice of rights for API tokens.

### Fixed
- `.gitignore` hid the Logs page and a sample file, so a fresh copy of `main` did not build. `scripts/dev/check.py` now reports hidden source files.
- Max Iterations, Max Tool Calls, No Memory, task planning, Disable, Start/Stop, and the default restart policy now do what they say.
- Tools and tokens of plugins and MCP servers survive a restart (`0007_stored_secrets.sql`), and servers built with the official MCP toolkits connect.
- Tool names with dots are sent in a form every provider accepts.
- Adding a tool in Workflows removed plugin and MCP permissions; Create Agent did not grant a tool's plugin; Pin in Memory failed; API tokens made in Settings could not start a run.
- Pages did not scroll in current Chrome, on phones and desktop: the main area swallowed the gesture.
- Cards have the same 16 px padding on every page and screen width. Card headings, helper text, and the workflow viewer had no styles at all.
- Narrow phones no longer show a second menu button that cut off the page title; use More.
- The chat could show "Queued" while a tool was waiting or running.

### Removed
- Settings that did nothing: `context.system_reserve` and `metrics_interval_sec`. `max_tool_steps` became Max Iterations.

## Unreleased — Run Reliability & Agent Skills (2026-12-24)

### Added
- **Agent skills (`0004_skills.sql`):** admins can review, approve, and assign `SKILL.md` instruction folders to agents. Agents see names and descriptions, and load full text on demand through the read-only `skill_load` tool. Added REST and JSON-RPC methods, a Skills page, and per-agent assignment. See `docs/AGENT_SKILLS.md`.
- **Agent delegation:** agents granted the `agent_delegate` tool can give each other single tasks. See `docs/AGENT_TOOLS.md`.
- **CI:** `.github/workflows/ci.yml` runs `scripts/dev/check.py` and `npm audit` on pull requests and pushes to `main`.
- **QA standard:** testing rules for every task (`AGENTS.md` section 8), QA Skills v3.7.0 as a pinned submodule, project QA context, and an optional evidence runner. See `docs/QA_ENGINEERING.md`.

### Changed
- `log_retention_days` now takes effect: activity logs older than the setting (default 14 days) are deleted at startup and daily. Audit logs are kept.
- Updated `vitest`, `jsdom`, and `vite` to clear all `npm audit` findings. Building or testing the frontend now needs Node.js 22.22+ or 24.15+.

### Removed
- Agent settings `auto_summarize` and `allow_replan`, which never had any effect. Saved values are ignored.

### Fixed
- The mobile navigation drawer no longer appears at the bottom of desktop pages.
- **F-01:** long conversations sent the oldest messages to the model instead of the most recent ones.
- **F-02:** an unexpected error, or a cancel before the run started, left the run `running` or `queued` and blocked the agent.
- **F-03:** tool results from earlier turns were replayed without the tool call they answer.
- **F-05:** streaming requests now retry temporary provider failures, using the agent's `max_retries`, as long as no output has arrived.

### Performance
- **F-04:** the cancel flag is checked every 0.25 s while streaming instead of once per token.

## Unreleased — Interactive Console & Inbound MCP Upgrade (2026-12-21)

### Added
- **AI Agent Control Center UX Redesign:**
  - Added `GET /api/v1/system/workforce-stats` (`system.py`, `system_service.py`) aggregating real SQLite workforce, run, token, tool, and memory metrics.
  - Added agent-scoped `memory_search` and `memory_store` built-in tools (`backend/app/tools/builtins/memory.py`) and wired `parallel_tools` for concurrent `read_only` tool execution in `RunService`.
  - Added **AI Workforce Office** (`WorkforceOffice.tsx`) with state-driven SVG desk doodles and live inspector on `OverviewPage.tsx`.
  - Added **Live Workflows** (`WorkflowsPage.tsx`, `LiveWorkflowCanvas.tsx`) with zoom/pan/pinch/fullscreen and infrastructure connector cards.
  - Added **Memory & Context Center** (`MemoryContextPage.tsx`) with segmented token budget bar, compaction toggle, search, pin, and CRUD.
  - Added **Guided 7-Step Agent Setup Wizard** (`AgentWizardPage.tsx`) on `/agents/new` prioritizing Gemini and least-privilege tool recommendations.
  - Configured & live-verified `Global AI Research Intelligence Agent` (`research-agent` profile, research-only tools, `gemini-3.5-flash-lite` live run + episodic memory capture).
- **Agent Core Infrastructure (`0003_agent_core.sql`):**
  - Added `backend/app/core/` (`intelligence.py`, `token_budget.py`, `memory_manager.py`, `planner.py`, `loop_controller.py`), `AgentCoreRepository`, `AgentCoreService`, and REST routes (`/execution-profiles`, `/agents/{id}/intelligence`, `/agents/{id}/memory*`, `/agents/{id}/runs/{run_id}/state`, `/recover`).
  - Integrated memory retrieval (wrapped as untrusted data), token-budgeted context compaction, structured task planning, `AgenticLoopController` safeguards, episodic auto-memory extraction, and interrupted-state tracking directly into `RunService`.
  - Added `AgentIntelligenceSection.tsx` (Basic/Advanced view, execution profile selector, manual memory manager) in `AgentDetailsPage.tsx`, and surfaced estimated context usage, memory refs, iteration count, completion reason, and task plan in `RunDetails.tsx`.
  - Added `docs/AGENT_CORE.md`, `backend/tests/unit/test_agent_core.py`, `backend/tests/integration/test_agent_core_api.py`, and `frontend/src/test/AgentCore.test.tsx`.
- **Console Browser TTS Auto-Read:** Added zero-dependency Web Speech API helper (`tts.ts`), per-message Read/Stop button, and toolbar Auto-read toggle (`TtsAutoRead.test.tsx`).
- **OpenCode Provider, Custom AI Provider Manager & Anthropic Adapter:**
  - Added migration `0002_opencode_custom_providers.sql` widening `provider_configs.provider_type` CHECK constraint to include `anthropic`, `opencode`, and `custom` without data loss.
  - Added `backend/app/providers/anthropic_adapter.py` (native Anthropic Messages API `/v1/messages` complete, SSE stream, tool use, `/v1/models`).
  - Added `backend/app/providers/opencode_adapter.py` (dedicated `opencode serve` HTTP adapter using `/global/health`, `/config/providers`, isolated `POST /session` + `POST /session/{id}/message`, and best-effort `/abort`; never invokes `/shell` and strips private `reasoning` parts).
  - Added `backend/app/providers/custom_adapter.py` (`openai_compatible` and `anthropic_compatible` protocol dispatch, `sanitize_custom_headers()` blocking auth/hop-by-hop/CRLF headers, per-provider `allow_loopback_http` opt-in).
  - Extended `ProviderService`, schemas, and `POST /api/v1/providers/{id}/test` with `manual_models` merging/fallback, separate `verify_inference` testing, `min_length=4` secret validation for short local OpenCode passwords, and `PROVIDER_DISABLED` enforcement in `stream_with_provider()`.
  - Updated `ProvidersPage.tsx` with `All | Built-in | OpenCode | Custom` filter tabs, Add/Edit modal for OpenCode/Custom/Anthropic, manual model list editor, Enable/Disable toggle, `Test` vs `Verify Inference` buttons, and `· manual` model badges; updated `AgentFormPage.tsx` to label disabled providers.
  - Fixed empty-state bug in `ProvidersPage.tsx` where creating the first provider from `state.status === "empty"` left the empty state visible.
  - Added `backend/tests/unit/test_new_providers.py` and `frontend/src/test/ProvidersPage.test.tsx`.
  - Added `docs/OPENCODE_INTEGRATION.md` and `docs/CUSTOM_PROVIDER.md`.
- **Agent Execution Edge Cases, Tool Activity Grouping & Failure Recovery:**
  - Root-cause fix for `TOOL_STEP_LIMIT` run `6f49f643-2dac-4e42-9cec-bedb7194c463` (4× repeated `web_search` DuckDuckGo HTTP 202 errors exhausting the 6-step budget):
    - Added duplicate identical call blocker (`TOOL_LOOP_DETECTED`, max 2 identical calls/run) and repeated-failure circuit breaker (`TOOL_CIRCUIT_OPEN`, skips a tool after 2 consecutive failures) in `RunService`.
    - Added graceful final tool-less synthesis pass (`tools=None`) at `max_tool_steps` so collected tool results are summarized instead of discarded.
  - Redesigned `ActivityTimeline.tsx` to intelligently group executions by tool/phase (`web_search · 3 executions · 2 failed`, `Processing results`) with expandable per-call details, auto-expanded error groups, and bounded mobile drawer scroll (`max-height: 32dvh`).
  - Added compact category-aware `FailurePanel.tsx` (`TOOL_STEP_LIMIT`, `TOOL_LOOP_DETECTED`, `PROVIDER_RATE_LIMITED`, `PROVIDER_AUTH_ERROR`, `TOOL_TIMEOUT`, `RUN_TIMEOUT`, `TOOL_ERROR`, `POLICY_DENIED`, `CONTROL_PLANE_RESTART`, etc.) with tailored recovery guidance and collapsible diagnostics.
  - Added synchronous retry lock (`retryInFlightRef`) and strict active `run_id` stale-event filtering in `ConsolePage.tsx`.
- **Mobile Overflow Hardening & Interactive Mermaid Diagram Viewer:**
  - Added lazy-loaded `mermaid` dependency and `MermaidDiagram.tsx` viewer (`securityLevel: "strict"` + DOM attribute/script sanitization, no `dangerouslySetInnerHTML`) supporting zoom in/out, mouse-wheel zoom, 2-finger pinch-to-zoom, pointer/touch pan, Fit-to-view, Reset (`100%`), Fullscreen (`Escape` close, Android safe-area insets), source code toggle + Copy, full original **SVG export**, and high-DPI theme-matched **PNG export** (capped at `4096 px`).
  - Kept unclosed streaming ```` ```mermaid ```` fences as streaming code blocks until closed, with graceful syntax-error fallback.
  - Hardened independent horizontal & vertical scrolling (`overflow: auto`, `max-width: 100%`, `overscroll-behavior: contain`) across wide Markdown tables, tall/wide code & JSON blocks, tool JSON payloads, and responsive images.
  - Added `MermaidDiagram.test.tsx`.
- **AI-First Interactive Console UI/UX Redesign:**
  - Compact console chrome mode in `AppShell.tsx` removing redundant header height/subtitle on mobile and maximizing conversation area.
  - New modular console components: `AgentSelector.tsx` (compact avatar + status dot popover), `ConsoleToolbar.tsx` (single compact row, single non-contradictory run status chip, no duplicate `WS:` badge), `RunDetails.tsx` (collapsible metadata panel), `ChatMessage.tsx` (open-canvas assistant messages, compact right-aligned user bubbles, `ToolActivityCard` for persisted `role="tool"` messages, unobtrusive hover/touch actions), and `ChatComposer.tsx` (integrated pill composer with circular Send/Stop, narrow-touch Return newline behavior, and `visualViewport` Android keyboard offset).
  - Refined `ActivityTimeline.tsx` grouping repetitive consecutive events into a lightweight inline disclosure row.
  - Added cohesive chat surface/bubble/composer design tokens in `frontend/src/index.css` (light/dark, ≥ 4.5:1 contrast, `prefers-reduced-motion`, compact mobile bottom tab bar).
- **Read-Only Web Research Tools & Automatic Tool-Calling Loop:**
  - Added `backend/app/tools/builtins/research.py` registering `web_search` (modular `duckduckgo` / `tavily` / `brave` / `searxng`), `web_fetch` (SSRF-guarded public HTML text extraction), `research_search` (arXiv Atom API), and `github_search` (GitHub repos & releases) through the existing `ToolRegistry` / `ToolExecutor`.
  - Added bounded automatic tool-calling loop in `RunService` plus native `tools` / `tool_call` / `functionResponse` serialization in `GeminiAdapter` and `OpenAICompatibleAdapter`.
  - Added basic JSON Schema property type checks in `ToolExecutor._validate_args()`.
  - Granted ONLY the 4 read-only research tools to `Global AI Research Intelligence Agent` (`dfd5fade-77c8-473c-ba65-d5a21e75108b`).
  - Added `permission_scope` to `BackendTool` and displayed `source_type · permission_scope · risk_level` in `AgentDetailsPage.tsx`.
- **Termux Backend Development Tooling:**
  - Installed `pytest 8.4.2`, `pytest-asyncio 0.26.0`, and `mypy 1.18.2` inside `backend/.venv`, and native ARM64 `ruff 0.17.8` via Termux `pkg`.
  - Added unit/security tests (`backend/tests/unit/test_research_tools.py`), tool-calling integration test (`test_chat_runs.py`), and Gemini/OpenAI tool-call streaming tests (`test_providers.py`).
- **New Documentation:** `docs/TERMUX_SETUP.md`, `docs/AGENT_TOOLS.md`, `docs/WEB_RESEARCH_INTEGRATION.md`, and `docs/AGENT_CONFIGURATION.md`.
- **Interactive Console Chat Interface:**
  - Pure-React GFM Markdown renderer (`ChatMarkdown.tsx`) with headings (H1–H6), bold/italic/strikethrough, nested & task lists, aligned tables, blockquotes, horizontal rules, safe `http(s)` links, escaped chars, raw HTML escaping, and streaming unclosed-fence handling.
  - Lightweight tokenizer syntax highlighter (`codeHighlight.tsx`) for Python, JS/TS, JSON, Shell, SQL, and YAML/TOML with one-click Copy button.
  - Expandable real-time `ActivityTimeline` backed by persisted `event_logs` (`category="run"`).
  - Collapsible `RunsPanel` with status badges, metrics, selection, and one-click `Retry`.
  - Auto-growing multiline composer (`Enter` send, `Shift+Enter` newline, preserves prompt on error, Stop button when running, prompt starter chips).
  - Smart auto-scroll with `el.scrollTo` fallback for older WebViews and floating `Jump to latest` button; message search filter; separate `.sr-only` `aria-live` stage announcer.
- **Backend Run Lifecycle & Event Reliability:**
  - Versioned `DomainEvent` envelopes (`version: 1`, monotonic per-run `sequence`).
  - Real lifecycle events: `run.queued`, `run.status` (`initializing`, `connecting_provider`, `generating_response`, `saving`), `run.cancel_requested`, `run.completed`, `run.failed`, `run.cancelled`.
  - Persisted discrete non-token run events in `event_logs` + optional `?run_id=` / `?category=` filters on `GET /api/v1/agents/{agent_id}/logs`.
  - Run timeout enforcement (`RUN_TIMEOUT`, default `120s`), terminal-state DB overwrite guard, startup `reconcile_orphaned_runs()`, and `POST /api/v1/agents/{agent_id}/runs/{run_id}/retry`.
  - WebSocket client hardening (`MAX_RECONNECT_ATTEMPTS = 10`, stop on `4401`, `online`/`offline` listeners, duplicate event-ID suppression, `onReconnect` REST resync).
- **Opt-in Inbound MCP Server (`POST /mcp`, Tier 1 read-only)** & modular read-only **Ponytail adapter** (zero new dependencies).
- **Documentation:** `docs/CHAT_INTERFACE_ASSESSMENT.md`, `docs/CHAT_INTERFACE.md`, `docs/WEBSOCKET_EVENTS.md`, `docs/CHAT_INTERFACE_CHANGELOG.md`, `docs/CHAT_INTERFACE_IMPLEMENTATION_REPORT.md`, and updates to existing specs.

### Fixed
- Fixed `RunService` `AGENT_NOT_FOUND` SQLite FK failure on `event_logs` (caught immediately by `pytest`).
- Fixed `RunService` tool execution `audit_logs` `actor_type` check constraint (`"system"` instead of `"agent"`).
- Fixed Gemini/OpenAI `httpx.TimeoutException` empty-string masking and raised default completion timeout (`60s` -> `120s`).
- Cleared stale run metrics/status when switching to an agent with zero runs.
- Preserved unsent composer prompt on API error; added `ErrorState` with Retry on history load failures.
- Fixed `scripts/termux/start.sh` foreground `exec` trap cleanup bug.
- Fixed Node 26 `localStorage` test stub in `frontend/src/test/setup.ts`.
- Updated stale `App.tsx` subtitle (`(runtime execution: M5)`).
