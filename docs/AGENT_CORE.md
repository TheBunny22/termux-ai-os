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

- **SQLite-native & Termux-friendly:** Zero external vector DBs or heavyweight ML packages. Retrieval scores every stored memory by keyword relevance (rare words count more), importance, and recency. It matches words. Set `memory.embedding_model` to match meaning too (see below).
- **Single source of truth:** All agents run through the same `RunService` + `backend/app/core/*` modules; profiles are templates only and never grant tool permissions.
- **Security by default:**
  - Memory is strictly isolated per `agent_id` (and optional `run_id` / `user_id` scope).
  - Secret-bearing content is rejected/redacted before storing in memory.
  - Retrieved memory is wrapped in untrusted data delimiters (`<memory_context trust="untrusted_data">`) so injected text cannot override system instructions.
  - Execution limits are validated and enforced server-side.
- **Honest observability:** Heuristic token counts (4 ASCII characters per token, 1 per other character) are explicitly labeled as estimates (`estimated: true`) alongside actual provider `usage` tokens.

## Related Documentation

- [DATABASE_DESIGN.md](DATABASE_DESIGN.md)
- [API_SPECIFICATION.md](API_SPECIFICATION.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
- [TERMUX_SETUP.md](TERMUX_SETUP.md)

## Run Reliability Guarantees

- **History:** the most recent whole turns are sent, in order and without gaps. Tool results are replayed together with the tool call they answer, and unpaired halves are dropped (`backend/app/core/history.py`).
- **Finalization:** every run ends as `completed`, `failed`, or `cancelled`, including after an unexpected error or a cancel before it starts. Unexpected errors are logged and reported as `INTERNAL_ERROR` without internal details.
- **Cancellation:** the cancel flag is polled every 0.25 s while streaming.
- **Provider retries:** temporary failures are retried up to the agent's `max_retries` with backoff, only before any output arrives. Rejected credentials are never retried.
- **Limits:** iterations, tool calls, time, and tokens come from one place, the agent's `loop` settings ([AGENT_CONFIGURATION.md](AGENT_CONFIGURATION.md)).
- **Approval:** when `loop.ask_before` covers a tool's risk level, the run pauses in stage `waiting_approval` until a person answers. Open questions live in memory: a restart ends the run and its question.
- **Skills:** see [AGENT_SKILLS.md](AGENT_SKILLS.md).

## Long Chats and the Context Window

Every prompt is built from these parts, and must fit `context_window - output reserve - safety_margin - tool schemas`:

| Part | Limit | When it does not fit |
|---|---|---|
| System prompt, current message | none | never cut; `overflow_warning` is set |
| Tool results kept for this run | `tool_reserve` | older turns make room, so tools have space from the start |
| Matching memories | `memory_reserve`, `retrieval_limit` | the least relevant are dropped |
| Chat summary | 6,000 characters | rewritten by the model to stay short |
| Recent turns | `history_budget` | older turns move into the summary |
| Tool results in the current run | what is left | older results are shortened first, then the latest batch shares the room |

- **Chats:** each agent can hold several (`agent_conversations`). They share long-term memory but not history. A run without a `conversation_id` continues the most recent chat. A delegated task always gets its own chat.
- **Running summary:** when the unsummarized messages pass three quarters of `history_budget`, the agent's own model folds all but the newest third into the saved summary. This is one extra model call every several turns, made after the reply is delivered. If it fails, nothing is lost: the next run tries again, and the prompt lists the user's own messages from any turn that does not fit. Turning `auto_compact` off disables it. Set `context.summary_model` to use a cheaper model from the same provider. Each summary's model and token count, and any failure, appear in the agent's logs.
- **Memory off:** the agent neither reads nor saves memories, and the memory tools are neither offered nor run. With `history_budget` 0 as well (the "No Memory" choice), each message is answered without earlier ones.
- **Memories:** an unrelated message retrieves nothing, except pinned memories (importance 0.99 or more), which always lead. Each memory carries its time, and the model is told that the later one is current when two disagree. `memory_store` accepts `replaces` (a memory ID) to remove an outdated memory; pinned ones cannot be replaced.
- **Credentials:** automatic storage and `memory_store` refuse text that contains a credential value. Mentioning the word "password" is fine.

## Search by Meaning

Off by default. Setting `memory.embedding_model` (for example `text-embedding-3-small`, or `gemini-embedding-001` for Gemini) also finds memories that share no words with the question.

- **What is sent:** the agent's memories, once each, and every search query, to the agent's own provider. Use it only if that provider may see them all.
- **Supported providers:** OpenAI, OpenRouter, Gemini, and custom OpenAI-compatible ones (including a local server), if they offer an embeddings model. Anthropic, OpenCode, and the unfinished llama.cpp adapter do not.
- **Ranking:** the average of the keyword score and the similarity, relative to the closest memory. Memories below `memory.embedding_min_similarity` (0.3) get no credit for meaning. Good values differ between models, so adjust it if unrelated memories appear.
- **Storage:** one vector per memory in SQLite. A changed memory, model, or provider makes the vector again at the next search.
- **Failure:** after 6 seconds or an error, the search uses keywords only.
