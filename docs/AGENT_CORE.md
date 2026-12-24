# Agent Core Engine — Architecture & Assessment

Centralized backend execution infrastructure for **Termux AI OS** providing SQLite-backed memory, context-window budgeting & compaction, configurable agentic loops, lightweight planning, execution state persistence, and per-agent intelligence configuration.

## 1. Current Baseline Assessment

Before Agent Core:
- `RunService` executed a bounded tool loop (`max_tool_steps`), duplicate-call blocker, repeated-failure circuit breaker, and final synthesis pass.
- **Gaps identified:**
  - No persistent working / short-term / long-term / episodic / semantic memory across runs.
  - No model context-window budget estimation, overflow protection, or conversation compaction.
  - Only `temperature`, `max_tokens`, and `max_tool_steps` were configurable per agent (no iteration/retry/no-progress thresholds, planning toggle, or reusable profiles).
  - No structured task plan tracking or persisted per-run execution state / restart resumability classification.
  - No context-budget observability in the Interactive Console.

## 2. Target Architecture

```mermaid
flowchart TD
    Req["Agent Request (REST / Console)"] --> RS["RunService"]
    RS --> CFG["AgentCoreService (Intelligence Config & Profiles)"]
    RS --> MEM["MemoryManager (SQLite: working / short / long / episodic / semantic)"]
    RS --> CTX["ContextManager & TokenBudgetManager (estimate, prioritize, compact)"]
    RS --> PLN["PlanningEngine (structured task steps, no private CoT)"]
    RS --> LOOP["AgenticLoopController (iterations, tool budget, loop & no-progress guards)"]
    RS --> STATE["ExecutionStateStore (agent_execution_states)"]
    RS --> TOOL["ToolExecutor (RBAC + per-agent permissions)"]
    RS --> PROV["ProviderService (native, OpenCode, Custom adapters)"]
    PROV --> UI["Interactive Console (RunDetails + ActivityTimeline)"]
```

## 3. Core Design Principles

- **SQLite-native & Termux-friendly:** Zero external vector DBs or heavyweight ML packages. Retrieval uses normalized keyword overlap + importance + recency with bounded SQLite queries.
- **Single source of truth:** All agents run through the same `RunService` + `backend/app/core/*` modules; profiles are templates only and never grant tool permissions.
- **Security by default:**
  - Memory is strictly isolated per `agent_id` (and optional `run_id` / `user_id` scope).
  - Secret-bearing content is rejected/redacted before storing in memory.
  - Retrieved memory is wrapped in untrusted data delimiters (`<memory_context trust="untrusted_data">`) so injected text cannot override system instructions.
  - Execution limits are validated and enforced server-side.
- **Honest observability:** Heuristic token counts (`chars / 4`) are explicitly labeled as estimates (`estimated: true`) alongside actual provider `usage` tokens.

## Related Documentation

- [DATABASE_DESIGN.md](DATABASE_DESIGN.md)
- [API_SPECIFICATION.md](API_SPECIFICATION.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
- [TERMUX_SETUP.md](TERMUX_SETUP.md)

## Run Reliability Guarantees

- **History:** the most recent messages are sent, in order. Tool results are replayed together with the tool call they answer, and unpaired halves are dropped (`backend/app/core/history.py`).
- **Finalization:** every run ends as `completed`, `failed`, or `cancelled`, including after an unexpected error or a cancel before it starts. Unexpected errors are logged and reported as `INTERNAL_ERROR` without internal details.
- **Cancellation:** the cancel flag is polled every 0.25 s while streaming.
- **Provider retries:** temporary failures are retried up to the agent's `max_retries` with backoff, only before any output arrives. Rejected credentials are never retried.
- **Skills:** see [AGENT_SKILLS.md](AGENT_SKILLS.md).
