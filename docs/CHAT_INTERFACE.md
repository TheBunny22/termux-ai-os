# Termux AI OS — Interactive Console (Agent Chat Interface)

> **Status:** Redesigned (AI-first conversational UI, 2026-12-21)  
> **Scope:** Modular Interactive Console (`frontend/src/features/console/`) backed by sequenced `RunService` lifecycle events (`backend/app/services/run_service.py`), automatic tool-calling loop, and persisted `event_logs`.

---

## 1. Architecture & Components

```text
AppShell.tsx (compact header + full-height edge-to-edge canvas when activeNavId === "console")
 └── ConsolePage.tsx
      ├── ConsoleToolbar.tsx   (single compact row: AgentSelector, single RunStatus chip, Details, Search, History, Refresh)
      │    └── AgentSelector.tsx (compact avatar + status dot + truncated name popover)
      ├── RunDetails.tsx       (collapsible technical metadata panel: model, provider, latency, tokens, run ID, timestamps, errors)
      ├── ChatMessage.tsx      (open-canvas AssistantMessage, compact right-aligned UserMessage, ToolActivityCard for role="tool", subtle Copy/Retry actions)
      │    ├── ChatMarkdown.tsx (zero-dependency pure-React GFM renderer + Copy code button)
      │    │    ├── codeHighlight.tsx (safe tokenizer syntax highlighter)
      │    │    └── MermaidDiagram.tsx (lazy-loaded interactive Mermaid viewer: zoom, pan, pinch, fit, reset, fullscreen, SVG/PNG export)
      │    └── ToolActivityCard.tsx (collapsible tool call/result JSON cards)
      ├── ChatSwitcher.tsx     (chat picker; New chat, rename, and delete buttons)
      ├── ActivityTimeline.tsx (grouped inline disclosure row by tool/phase; auto-expands error groups; bounded drawer scroll; replay-gap notice)
      ├── FailurePanel.tsx     (compact category-aware failure card with tailored recovery actions & collapsible diagnostics)
      ├── RunsPanel.tsx        (collapsible run history side panel / mobile overlay with Retry)
      └── ChatComposer.tsx     (unified pill composer, auto-grow textarea, circular Send/Stop, visualViewport Android keyboard offset)
```

- **No duplicate connection badges:** Socket status lives in the compact `AppShell` header (`Live` / `Connecting` / `Offline`). `ConsolePage` shows an unobtrusive banner only when `reconnecting` or `disconnected`.
- **Single added frontend dependency:** `mermaid` (lazy-loaded via dynamic `import("mermaid")` so plain-text chats stay lightweight; runs with `securityLevel: "strict"` plus DOM sanitization removing `<script>`, `on*` attributes, and unsafe URL schemes).
- **Uses existing backend APIs:** `agentsApi.list`, `runsApi.{create,list,listChats,createChat,renameChat,deleteChat,get,cancel,retry,messages,activityLogs}`, and WebSocket channel `agent:<agent_id>`.

---

## 2. Visual Hierarchy & Design Tokens

Defined in `frontend/src/index.css` (`--chat-canvas`, `--chat-surface`, `--chat-user-bg`, `--chat-user-border`, `--chat-composer-bg`, `--chat-composer-shadow`, `--chat-code-bg`, `--chat-code-head`, `--chat-border-subtle`) with full light/dark mode parity (`prefers-color-scheme` + toggle):
- **Conversation first:** Assistant responses render directly on `--chat-canvas` (no enclosing dashboard card), `max-width: 72ch`, `15.5px` / `1.62` line height.
- **User messages:** Right-aligned subtle rounded bubble (`max-width: min(82%, 580px)` on desktop, `88%` on mobile).
- **Technical metadata hidden by default:** Model, provider, latency, input/output tokens, run ID, and timestamps live inside the collapsible `RunDetails` panel.
- **Unobtrusive actions:** Small icon-only Copy/Retry buttons reveal on hover/focus on desktop and stay subtly accessible on touch devices.
- **Mobile (`< 900 px`):** Compact 44 px header + 44 px toolbar + edge-to-edge scrolling thread + `visualViewport`-aware composer + compact bottom tab bar (`56 px + env(safe-area-inset-bottom)`). Zero horizontal overflow down to `360 px`.

---

## 3. Message, Tool-Calling & Streaming Lifecycle

1. User submits a prompt (`Enter` on desktop; natural Return on narrow touch devices or circular Send button). Unsent text is **preserved** if the API call fails.
2. `POST /api/v1/agents/{agent_id}/runs` returns `202 Accepted` (`status="queued"`), persists the user message in `agent_messages`, and emits `run.queued`.
3. `RunService._execute_run()` emits truthful milestone events (`initializing`, `connecting_provider`, `tool_running`, `processing_results`, `generating_response`, `saving`, and terminal `completed` / `failed` / `cancelled` / `timed_out`).
4. Permitted tool calls execute through `ToolExecutor` (`run.tool_call` / `run.tool_result`), persist as `role="tool"` rows in `agent_messages`, and render inside collapsible `ToolActivityCard` rows.
5. **Tool loop & circuit breakers (`RunService`):** Identical `(tool_name, args)` calls beyond 2 per run are short-circuited (`TOOL_LOOP_DETECTED`); tools that fail 2 consecutive times in a run are skipped for the rest of the run (`TOOL_CIRCUIT_OPEN`), preventing wasted budget on rate-limited endpoints (e.g., DuckDuckGo HTTP 202).
6. **Graceful budget synthesis:** Reaching Max Iterations or Max Tool Calls runs one final tool-less pass (`tools=None`) asking the model to summarize already-collected outputs and disclose unavailable tools (`message.metadata.tool_step_limit_reached = true`). If no final response is produced, `TOOL_STEP_LIMIT` is raised.
   - **Approval:** a banner on every page shows the tool and its input with Approve and Deny. The chat shows "Waiting for your approval".
   - **Stopped agent:** the message box is locked and offers Start Agent.
7. Token usage snapshots replace per-step (preventing Gemini cumulative SSE inflation) and sum only across distinct tool-loop steps.
8. Client enforces a synchronous retry lock (`retryInFlightRef`), verifies terminal status before retrying, ignores stale events from non-active `run_id`s, suppresses duplicate event IDs, ignores out-of-order `sequence <= lastSeq`, and never reverts a terminal run back to an active state.

---

## 4. Safe GFM Markdown & Syntax Highlighting

- Headings `H1`–`H6`, bold, italic, strikethrough, inline code, escaped characters.
- Ordered, unordered, nested, and task lists (`- [x]` / `- [ ]`).
- GFM tables with alignment and horizontal scrolling inside `.chat-md-table-wrap`.
- Blockquotes and horizontal separators (`---`).
- Fenced code blocks with language badge, syntax highlighting (`python`, `js`/`ts`/`tsx`/`jsx`, `json`, `bash`/`sh`, `sql`, `yaml`/`toml`), horizontal scrolling, and one-click Copy (raw code).
- Safe hyperlinks (`http://` and `https://` only with `rel="noopener noreferrer"`; `javascript:` / `data:` blocked).
- Streaming edge cases: unclosed code fences show `· streaming…` (including unclosed ```` ```mermaid ```` fences, avoiding parse flicker until closed), incomplete tables render safely, raw HTML displays as escaped text.
- **Mobile overflow & large content:** Wide Markdown tables (`.chat-md-table-wrap`), tall/wide code & JSON blocks (`.chat-codeblock-pre`), tool JSON payloads (`.chat-tool-body`), and images (`max-width: 100%; height: auto`) scroll independently inside their own bounded containers with `overscroll-behavior: contain` without causing application-wide horizontal overflow.
- **Interactive Mermaid viewer (`MermaidDiagram.tsx`):** Zoom in/out (`25%`–`400%`), desktop mouse-wheel zoom (`Ctrl`/`Meta` + wheel inline; plain wheel in fullscreen), 2-finger mobile pinch-to-zoom, pointer/touch drag pan (`touch-action: pan-y` at default zoom so page scroll stays natural, `none` when zoomed/fullscreen), Fit-to-container, Reset (`100%`), Fullscreen modal (`Escape` to close, safe-area insets), Source code toggle + Copy, complete original **SVG export**, and high-DPI theme-matched **PNG export** (capped at `4096 px`). Graceful syntax-error fallback displays the error and raw source.

---

## 5. Accessibility & Error Recovery

- **Four mandatory states:** Loading, Empty (no agents / welcome state with prompt starter chips), Success, and Error (with Retry).
- **Screen readers:** Separate `.sr-only` `aria-live="polite"` status announcer announces stage changes only (never every token delta).
- **Reduced motion & transparency:** Disables blinking cursor, transitions, and backdrop blur when requested by OS preferences.
- **Keyboard support:** `Escape` closes `AgentSelector`; visible focus outlines on all interactive controls.

---

## 6. Known Limitations

- LLM runs execute inside the FastAPI control-plane process (`RunService`) rather than inside isolated worker subprocesses (`worker.py` handles heartbeats/lifecycle only).
- Streaming token deltas are not persisted in SQLite — refreshing mid-run recovers the persisted discrete activity timeline, tool messages, and final saved message upon completion.
- Automated Vitest runs execute in `jsdom`; live visual verification on physical Android Chrome (including virtual keyboard height) remains a manual device check.
- Related docs: [AGENT_TOOLS.md](AGENT_TOOLS.md), [WEB_RESEARCH_INTEGRATION.md](WEB_RESEARCH_INTEGRATION.md), [WEBSOCKET_EVENTS.md](WEBSOCKET_EVENTS.md), [TESTING_STRATEGY.md](TESTING_STRATEGY.md).
