# Agent Tool Registry & Execution Architecture

All builtin, plugin, and MCP tools share a single registry and security enforcement gateway.

## 1. Core Components

| Module | Responsibility |
|---|---|
| `backend/app/tools/base.py` | Typed contracts: `ToolDefinition`, `ToolExecutionContext`, `ToolInvocationResult`, `ToolHandler` |
| `backend/app/tools/registry.py` | In-memory handler map synced with SQLite `registered_tools`; prevents cross-source name hijacking |
| `backend/app/tools/executor.py` | Mandatory security gateway: global enable check, default-deny per-agent RBAC, JSON Schema validation, workspace confinement, timeout, output byte cap, secret redaction, `event_logs`, `audit_logs`, and WS events |
| `backend/app/tools/builtins/workspace.py` | Builtin workspace/time tools (`time.now`, `workspace.list_files`, `workspace.read_file`, `workspace.write_file`, `workspace.search_text`) |
| `backend/app/tools/builtins/research.py` | Builtin read-only public web research tools (`web_search`, `web_fetch`, `research_search`, `github_search`) |
| `backend/app/tools/builtins/skills.py` | Builtin read-only `skill_load` tool for assigned skills |

## 2. Registered Builtin Tools

| Tool Name | Scope | Risk | Timeout | Max Output | Purpose |
|---|---|---|---|---|---|
| `time.now` | `time:read` | `low` | 5s | 64 KiB | Current UTC ISO-8601 timestamp |
| `workspace.list_files` | `workspace:read` | `low` | 10s | 64 KiB | List files inside agent workspace |
| `workspace.read_file` | `workspace:read` | `low` | 10s | 64 KiB | Read UTF-8 file inside agent workspace |
| `workspace.write_file` | `workspace:write` | `medium` | 10s | 64 KiB | Write UTF-8 file inside agent workspace |
| `workspace.search_text` | `workspace:read` | `low` | 15s | 64 KiB | Text search inside agent workspace |
| `web_search` | `web_research:read` | `low` | 30s | 32 KiB | Public web search via configured provider |
| `web_fetch` | `web_research:read` | `low` | 30s | 32 KiB | SSRF-guarded HTML/text extraction |
| `research_search` | `web_research:read` | `low` | 30s | 32 KiB | arXiv Atom API paper search |
| `github_search` | `web_research:read` | `low` | 30s | 32 KiB | GitHub repository search & repo releases lookup |
| `skill_load` | `read_only` | `low` | 10s | 64 KiB | Read an assigned skill; granted by assigning a skill ([AGENT_SKILLS.md](AGENT_SKILLS.md)) |
| `agent_delegate` | `agents:delegate` | `medium` | 300s | 64 KiB | Give one task to a teammate agent and return its answer |

> No unrestricted shell/terminal execution tool exists.

## 3. Automatic Tool-Calling Loop (`RunService`)

0. If the agent's `loop.ask_before` covers the tool's risk level, a person must approve each call first (`TOOL_NOT_APPROVED` when denied or unanswered).
1. `RunService._allowed_tool_specs(agent_id)` intersects:
   - Explicit `agent_permissions` rows with `scope_type='tool'` and `allowed=1`
   - Globally enabled rows in `registered_tools` (`enabled=1`)
   - Currently loaded handlers in `ToolRegistry`
2. Only those `ToolSpec`s are passed to the provider adapter (`GeminiAdapter` or `OpenAICompatibleAdapter`).
3. If the model emits `tool_call` chunks, `RunService` executes each through `ToolExecutor.execute(..., actor_type="system", actor_id=agent_id, run_id=run_id)`.
4. `ToolExecutor` emits `run.tool_call` and `run.tool_result` WS events, appends `event_logs` (`category="tool"`), and writes `audit_logs` (`tool.executed`, `tool.failed`, or `tool.denied`).
5. `RunService` persists each result as a `role="tool"` row in `agent_messages`, feeds it back to the provider, and continues up to the agent's `loop.max_iterations` and `loop.max_tool_calls`.
6. Cancellation is checked before and after every step and tool call.

## 4. Permission Enforcement & Input Validation

- **Default-deny:** Agents have zero tools until explicitly granted via `PUT /api/v1/agents/{agent_id}/permissions`.
- **Plugin & MCP double-gate:** Plugin tools additionally require the owning plugin to be enabled and assigned to the agent; MCP tools additionally require the owning server to be enabled and assigned.
- **Schema checks:** `ToolExecutor._validate_args()` validates that arguments are a JSON object, all `required` top-level keys exist, and present properties match declared JSON Schema types (`string`, `integer`, `number`, `boolean`, `array`, `object`).
- **Audit actor constraint:** Tool invocations performed by `RunService` record `actor_type="system"` with `actor_id=agent_id` to satisfy the SQLite `audit_logs` `CHECK` constraint.

- **Names sent to providers:** providers accept only letters, digits, `_`, and `-`. `RunService` sends `workspace.write_file` in that form and maps the answer back.

## MCP Servers

- The client speaks standard MCP over stdio and Streamable HTTP (JSON or event-stream replies, session IDs, paged tool lists). Each operation opens its own short session.
- Stdio programs are limited to `python`, `python3`, and `node`. Install the server first and give the path of its script; `npx` and `uvx` are not allowed.
- Variables a stdio server needs, such as a token, are named on the MCP page. Their values are encrypted and passed to that server only.
- After a restart of the backend, enabled plugins load again if their files are unchanged, and enabled MCP servers reconnect in the background with a few retries.

## 5. Agent Delegation

- Grant `agent_delegate` to every agent that should take part. Granted agents can call each other; all others are unreachable.
- QuantumHare team: `scripts/quantumhare/import_team.py --update` adds missing tools and answer room to agents that already exist. It keeps their chats and memories, and tools that you switched off stay off. `--replace` deletes and recreates them.
- The teammate runs the task with **its own** tools and permissions, in its own conversation. Granting delegation therefore lets an agent indirectly use what its teammates can do.
- Delegation is one level deep: a delegated run cannot delegate again. It also counts toward the teammate's concurrent run limit.
- The calling run's timeout (120 s by default) includes the wait. Cancelling the calling run cancels the delegated run.

## 6. Management API & UI

- `GET /api/v1/tools` — list registered tools (includes `permission_scope`, `risk_level`, `enabled`, `timeout_sec`, `input_schema`)
- `PATCH /api/v1/tools/{tool_id}` — admin toggle `enabled`, `timeout_sec`, `max_output_bytes`
- `GET /api/v1/tools/history` — query `event_logs` (`category="tool"`)
- `POST /api/v1/agents/{agent_id}/tools/invoke` — manual operator tool invocation through `ToolExecutor`
- UI: Plugins → All Tools turns a tool on or off for every agent and sets its time and output limits. `AgentDetailsPage.tsx` displays dynamic tool toggles with `source_type · permission_scope · risk_level` (and `disabled` when globally disabled) plus a manual JSON tool runner.

## Related Documentation

- [WEB_RESEARCH_INTEGRATION.md](WEB_RESEARCH_INTEGRATION.md)
- [AGENT_CONFIGURATION.md](AGENT_CONFIGURATION.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
- [WEBSOCKET_EVENTS.md](WEBSOCKET_EVENTS.md)
