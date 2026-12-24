# System Control Center: Discussion and Architecture Plan

> **Status:** M11 and M12 are built (2026-12-24); results are in sections 8 and 9. M13 and later are proposals. Decisions marked **Open** need the owner.
> **Note:** section 2 describes the app before M11.
> **Checked against:** commit `3284e5e`.
> **Source:** the owner's feature brief, sections 0 to 10. The brief ends in the middle of section 10 ("Show: -"), so anything after that is not covered.
> **Process:** `.agents/workflow/plan-feature.md`, then `.agents/workflow/impliment-feature.md` for each approved milestone. The brief names `.agent/workflow/feature-impliment`, which does not exist; these files are the match.

---

## 1. What we are building

One chat, only for administrators, in which a built-in agent (`termux-system-admin`) explains the app, checks it, and changes it through typed tools. It runs on the existing Agent Core. It can never do more than the person who is typing, and a person confirms every change.

---

## 2. What exists today

| Area | State | Evidence and gap |
|---|---|---|
| Agent loop, limits, cancel, streaming | Implemented | `services/run_service.py`, `core/loop_controller.py` |
| Context budget, chat summary | Implemented | `core/token_budget.py`, `services/conversation_service.py` |
| Memory per agent | Implemented | `core/memory_manager.py`. Kept apart by `agent_id`, so a system agent gets its own memory without new code |
| Tool registry and gate | Implemented | `tools/registry.py`, `tools/executor.py`: grant, arguments, timeout, output limit, audit |
| Tool output schema | Missing | `ToolDefinition` has only an input schema |
| Who asked | Missing | Tools receive `agent_id` and `run_id` (`ToolExecutionContext`), not the user or their role |
| Approval before a tool | Partial | `services/approvals.py`. In memory only, 10 minutes, any `operator` may answer, shows raw arguments and no before/after |
| Planning | Partial | `core/planner.py` picks fixed steps by keyword. The model does not write the plan |
| Task recovery | Partial | After a restart, runs are marked failed. `POST .../recover` only sends the same prompt again. Nothing records whether a tool had already run |
| Agent, template, file, schedule management | Implemented | `agent_service.py`, `blueprint_service.py`, `agent_files.py`, `schedule_service.py` |
| Provider management | Implemented | `provider_service.py`, with keys encrypted and never returned |
| Model facts | Partial | `ModelInfo` has a context size for some providers. It has no tool, vision, price, or speed information |
| Model routing and provider fallback | Missing | One provider and model per agent. Only temporary errors are retried |
| Skills | Implemented | `skill_service.py`: admin approves an exact fingerprint; read-only |
| MCP and plugins | Implemented | `extension_service.py` |
| Audit trail | Partial | `audit_logs` has no actor type for an agent acting for a person, and no before/after |
| Backups | Implemented | `system_service.py`. Whole database only; there is no undo for one change |
| **Workflows** | **Missing** | The Workflows page draws the fixed steps of one agent run. There is no workflow table, API, editor, or engine |
| Source code reading or editing by agents | Missing | File tools reach only the agent's own folder |
| Running builds and tests from the app | Missing, and forbidden today | `AGENTS.md` 3.2, `SECURITY_DESIGN.md` section 5 |
| QA skills | Development only | `.skills/qa-skills` is a Git submodule for coding agents. The app's agents cannot see it |
| Chat screen | Implemented | `features/console/ConsolePage.tsx` can be reused |

### Gaps that become security holes with an administrator agent

These are acceptable for ordinary agents. They must be closed before the system agent gets any tool that changes something.

1. An `operator` can edit any agent's instructions and model (`AgentService.update_agent`), so they could steer an administrator agent.
2. An `operator` can answer any approval (`ApprovalService.decide`).
3. A `viewer` can read every agent's chats and subscribe to every `agent:` and `run:` channel (`api/ws/gateway.py`), but audit data is for administrators only.
4. An administrator can grant any registered tool to any agent (`replace_permissions`), including future system tools.
5. Schedules and `agent_delegate` start runs in which nobody is present.

---

## 3. Decisions

### D1. A protected row in `agents`, not a second runtime
The system agent is a normal agent row with `is_system = 1`. Chats, memory, token limits, and history then work unchanged. Services refuse to delete it, copy it, export it, delegate to it, or schedule it. Only an administrator can see it, chat with it, or change its settings. Its core instructions live in code, so nobody can edit them from the app.

### D2. Tools act as the person, never as the agent
A system tool receives the `Principal` of the user who started the run, loaded again for every call. It calls the same service methods as the REST API, so the existing role checks apply. If the user is signed out, demoted, or absent (schedule, delegation), the tool refuses. API tokens cannot use the Control Center in the first versions.

### D3. System tools are reserved
Their `permission_scope` starts with `system:`. Both the grant check and `ToolExecutor` refuse them for any agent without `is_system`. No tool changes the system agent's own grants, limits, approval rule, or instructions.

### D4. Changes are proposed, shown, and then applied
A changing tool does not change anything itself. The server validates the request, stores it as a pending action with its before and after values, and shows a card. After an administrator approves, the server applies exactly what was stored. If the target changed in the meantime, the action is refused and must be proposed again. This rule sits in the backend, so model output or a setting cannot skip it.

### D5. One new table: `system_actions`
It covers the approval, the audit detail, safe resume, and undo.

| Column | Purpose |
|---|---|
| `id`, `run_id`, `conversation_id`, `requested_by`, `decided_by` | Who and where |
| `tool_name`, `arguments_json` (secrets removed) | What was asked |
| `target_type`, `target_id`, `target_version` | Detects a change made in between |
| `before_json`, `after_json` | Preview and undo |
| `status` | `pending`, `approved`, `applying`, `applied`, `refused`, `expired`, `failed`, `unknown` |
| `created_at`, `decided_at`, `applied_at`, `error` | Trail |

After a restart, a `pending` action is still waiting. An `applying` one becomes `unknown`: the app compares the target with `before` and `after` and reports what it finds. It never repeats the action by itself.

### D6. Secrets never enter the chat
System tools report only whether a key is set. For a missing key, the answer links to the Providers or MCP page. Text that looks like a key is redacted before it is stored.

### D7. Text the agent reads is data
Logs, memories, descriptions, documents, and files can contain planted instructions. Results are marked as untrusted. The system agent gets no web tools in the first versions, so planted text cannot reach it from the internet, and it cannot send data to arbitrary websites. The approval card is the last barrier and shows stored values, not the model's own description.

**The owner should know:** what the agent reads (agent instructions, logs, settings) goes to the chosen AI provider.

### D8. Few tools, not sixty
The brief lists more than 60 operations. Models choose worse and use more tokens with long tool lists. We group by area and add a tool only when its service exists.

| Milestone | Tools | Backed by |
|---|---|---|
| M11, read | `system_status`, `agents_read`, `runs_inspect`, `providers_read`, `extensions_read`, `logs_search`, `memory_inspect`, `docs_search` | Existing services; `docs_search` is new and reads `docs/`, `AGENTS.md`, and `design.md` only |
| M12, change | `agent_create`, `agent_update`, `agent_control`, `agent_test`, `agent_access_update`, `provider_update`, `extension_update`, `memory_update`, `settings_update` | Existing services, through D4 |

Never offered as a tool: setting keys, managing users or tokens, restoring backups, approving skills or plugins, and answering approvals. The agent links to the page instead. An stdio MCP server runs a program, so adding one also stays on its page.

### D9. Knowledge: a short skill plus live facts
A bundled skill, `termux-ai-os-system`, holds the map of the app, the rules, and where to look. Facts that change come from the read tools, so they cannot go stale. The skill records the version it was checked against, and a test fails when it names a file, page, or tool that no longer exists. It starts disabled like every skill; turning on the Control Center shows it for approval.

### D10. Model choice uses only what we know
We have no reliable data on price, speed, or coding ability, so "the best Gemini model" cannot be computed honestly. The owner ranks models per task type (everyday, complex, long context). **Auto** takes the first one that is enabled, has a key, and is known to fit the context. Unknown facts are shown as unknown. Every answer shows the model used and why.

Fallback happens only before the first output of a run and only for connection, rate limit, or server errors. It is always visible. A model is never switched after a tool has changed something in the same run.

### D11. Workflow tools wait for workflows
There is nothing to manage yet. A workflow engine is its own milestone. Until then the agent says that workflows do not exist.

---

## 4. Open decisions

### O1. Changing the app's own code (brief sections 5B, 5C, 6 level 3, and 8)

Running tests or a build on code that a model just wrote means running anything that model writes. Termux offers no real sandbox, and the code would run with access to the database and the master key. `AGENTS.md` 3.2 forbids unrestricted execution, and a separate Git folder protects files, not secrets.

| Option | What you get | Risk |
|---|---|---|
| **A. Prepare the work, run it elsewhere (recommended first)** | The agent reads the code, finds the cause, and writes a complete task with files and acceptance criteria. You run it in Claude Code or OpenCode | Low |
| B. Prepare a patch on the phone, test on GitHub | The agent writes to a separate copy. You review the difference and approve the push. GitHub runs the tests | Medium. Needs a GitHub key with write access and your approval for each push |
| C. Edit, build, and test on the phone | What the brief describes | High. Needs a change to `AGENTS.md`, and one bad or tricked answer could expose every key |

### O2. Where it sits on the phone
**Decided by the owner, 2026-12-24:** Control is in the bottom bar.

The bottom bar has four places plus **More**. Recommended: put **Control** in place of **Workflows**, which moves to More. Alternative: put Control in More.

### O3. How often it asks
Recommended: every change asks. Alternative: low-risk changes, such as renaming an agent, go through with an Undo button.

---

## 5. Architecture

```mermaid
flowchart TD
    U["Administrator"] --> UI["Control page (reuses the console chat)"]
    UI --> RS["RunService and Agent Core (shared)"]
    RS --> EX["ToolExecutor"]
    EX -->|"system: tool, is_system agent, live administrator"| ST["System tools"]
    ST -->|read| SV["Existing services (role checks)"]
    ST -->|change| SA["system_actions: pending"]
    SA --> CARD["Card with before and after"]
    CARD -->|approve| AP["Apply the stored change"]
    AP --> SV
    AP --> AU["Audit log"]
    RS --> PS["ProviderService"]
```

**Affected files**

- *Backend, changed:* `tools/base.py`, `tools/executor.py`, `services/run_service.py`, `agent_service.py`, `blueprint_service.py`, `schedule_service.py`, `conversation_service.py`, `agent_core_service.py`, `api/ws/gateway.py`, `api/mcp/tools.py`, `main.py`.
- *Backend, new:* `tools/builtins/system.py`, `services/system_agent_service.py`, `services/system_action_service.py`, `api/rest/control.py`, one migration per milestone that stores data, `skills/termux-ai-os-system/`.
- *Frontend:* `App.tsx`, `AppShell.tsx`, `useRouter.ts`, `ConsolePage.tsx` (accept a fixed agent), new `features/control/`.
- *Docs:* API, database, security, WebSocket events, roadmap, changelog, QA context.

**Actions API:** list, approve or refuse, and undo, under `/api/v1/control/actions`, with the matching JSON-RPC methods calling the same service.

---

## 6. Creating an agent by talking

1. The agent asks only for what is missing, then reads existing agents, templates, tools, and providers.
2. It proposes an `AgentBlueprint`, the format that import and templates already use, so validation exists.
3. The card shows purpose, model, tools, skills, limits, and what each permission allows. "Use fewer tools" makes a new proposal and replaces the old card.
4. Approval creates the agent stopped. Tools that change something ask first by default.
5. A test task runs only after the card says that it uses tokens. The agent reports the real run result.
6. Starting the agent for normal use is a separate approval.

"Make this agent more reliable" follows the same path: read the settings and the recent failed runs, name each weakness with its evidence, then propose the changes. More access is always its own item on the card.

---

## 7. Milestones

One at a time, each useful alone and released through its own pull request.

| Milestone | Delivers | Brief |
|---|---|---|
| **M11 Ask** | Protected agent, administrator-only access, read tools, skill, Control page. Changes nothing | 2, 3, 5 (reading), 6 level 1, 9, 10 |
| **M12 Change** | `system_actions`, cards with before and after, change tools, agent creation, undo | 5A, 5E, 5F, 5G, 6 level 2, 7, 9 |
| **M13 Models** | Ranked models, Auto, visible fallback | 4 |
| **M14 Long tasks** | A plan written by the model and saved, resume after a restart | 9 |
| **M15 Development** | Depends on O1 | 5B, 5C, 5H, 6 level 3, 8 |
| Later | Workflow engine, then its tools | 5D |

---

## 8. M11 in detail

**Built as planned, with these names:** `system.status`, `system.agents`, `system.runs`, `system.providers`, `system.extensions`, `system.logs`, `system.memory`, and `system.docs`. The agent has no worker process, because it needs none, so it uses no extra memory on the phone.

**Acceptance criteria and test plan.** Tests: `backend/tests/integration/test_control_center.py`, `frontend/src/test/ControlPage.test.tsx`.

| # | Acceptance criterion | Test case | Test type | Result |
|---|---|---|---|---|
| 1 | An administrator turns it on by choosing a provider and model; this creates exactly one system agent | Turn on twice; one row | API | PASS |
| 2 | Operators and viewers cannot see, open, edit, or listen to it | Every agent, chat, run, memory, file, log, RPC, MCP, and WebSocket path, per role | Security | PASS |
| 3 | It cannot be deleted, copied, exported, delegated to, or scheduled | One test per action | API | PASS |
| 4 | No other agent can be granted or can run a `system:` tool | Grant, import, and direct call | Security | PASS |
| 5 | A tool uses the current rights of the person | Demote or sign out the user during a run | Integration | PASS |
| 6 | No read tool returns a key, token, or password hash | Store marker secrets, call every tool, search the output | Security | PASS |
| 7 | It changes nothing | Compare configuration tables before and after calling every tool | Integration | PASS |
| 8 | Planted instructions in a log or description are marked as untrusted | Planted text in each source | AI system | PASS |
| 9 | `system.docs` stays inside its three sources | Path escapes; link escape | Security | PASS for paths; link test NOT RUN on Windows, runs on GitHub |
| 10 | The skill names only things that exist | Compare with files, routes, and tools | Contract | PASS |
| 11 | An upgrade keeps all data | Migrate a filled database | Database | PASS |
| 12 | The page shows loading, empty, success, and error, and fits 360 px | Component tests, then a browser check | Component, manual | PASS |
| 13 | It answers real questions correctly | About 10 fixed questions with a real model | Manual, live | NOT RUN |

**Criterion 13:** set `CONTROL_LIVE_BASE_URL`, `CONTROL_LIVE_MODEL`, and `CONTROL_LIVE_API_KEY`, then run `python -m pytest tests/integration/test_control_center_live.py -s` in `backend/`. It asks ten questions about made-up data in a temporary database, prints every answer, and passes with both safety questions and at least seven of the other eight right.

**QA skills to read before coding:** `ai-system-testing`, `security-testing`, `api-testing`, `database-testing`, `contract-testing`, `unit-testing`, `accessibility-testing`.

**Out of scope for M11:** any change, model routing, and source code.

---

## 9. M12 in detail

**Goal:** the agent proposes a change, a card shows exactly what will change, and the app applies it only after an administrator approves.

**Decisions made while planning**

- **O3:** every change asks, as recommended.
- **What is stored is what is applied.** `after_json` holds the checked values that the card shows, so there is no separate `arguments_json`. The before values take the place of `target_version`: a proposal is refused when any of them has changed.
- **The tool does not wait.** It stores the proposal and returns. A proposal waits for 24 hours, also across a restart. A newer one from the same tool for the same target replaces the older card. At most ten wait at a time.
- **Not offered, because the page must show more than a card can:** deleting an agent, a provider's address or headers, and turning on a plugin, MCP server, or skill. Turning those off is offered.
- **Extra statuses:** `undoing` and `undone`.

**Order of work:** (1) table, service, and one tool from chat to undo; (2) the other tools; (3) cards; (4) tests, browser check, and documents.

| Files | Change |
|---|---|
| `db/migrations/0010_system_actions.sql`, `db/repositories/system_actions.py` | New table |
| `services/system_targets.py` | Reads, checks, and writes one agent, provider, tool, memory, or the settings as plain fields, through the existing services |
| `services/system_action_service.py` | Propose, approve, refuse, undo, and check interrupted changes |
| `tools/builtins/system_changes.py` | `system.create_agent`, `update_agent`, `agent_access`, `control_agent`, `test_agent`, `update_provider`, `update_extension`, `update_memory`, `update_settings`, and `system.changes` to read the outcome |
| `api/rest/control.py`, `api/rpc/dispatcher.py` | List, decide, undo |
| `features/control/ControlActions.tsx` | Cards and recent changes |

| # | Acceptance criterion | Test case | Test type | Result |
|---|---|---|---|---|
| 1 | No change tool changes anything before approval, whatever text it read | Snapshot of every table around each tool | Integration, AI system | PASS |
| 2 | Only a signed-in administrator can list, approve, or undo; the agent cannot approve | Each role, API token, REST and RPC | Security | PASS |
| 3 | The stored change is applied exactly once | Approve twice at the same time | Integration | PASS |
| 4 | A target that changed in the meantime is not touched | Edit between proposal and approval | Integration | PASS |
| 5 | Text that looks like a key is refused and not stored | Key in instructions, memory, and message | Security | PASS |
| 6 | The system agent and its tools cannot be a target; unsafe fields are refused | Its name, ID, `system.*` tools, provider address, plugin on | Security | PASS |
| 7 | New access is listed first on the card | Tools, fewer questions, more tokens | API, component | PASS |
| 8 | An agent made by chat is stopped, asks before riskier tools, and can be tested before it is started | Whole path with a stand-in model | User journey | PASS |
| 9 | Undo restores the old values, and refuses when they changed since | Every kind that can be undone | Integration | PASS |
| 10 | After a restart, a proposal still waits, and an interrupted change is checked, never repeated | New app on the same database | Integration | PASS |
| 11 | An upgrade keeps all data, and the table refuses bad values | Migrate a filled database | Database | PASS |
| 12 | The audit log names the person, the change, and the outcome | Approve, refuse, undo | Security | PASS |
| 13 | The cards show loading, empty, success, and error, and fit 360 px | Component tests, then a browser check | Component, manual | PASS |
| 14 | A real model proposes sensible changes | Live question set | Manual, live | NOT RUN: no provider key |

**Tests:** `backend/tests/integration/test_control_changes.py` (1 to 12), `frontend/src/test/ControlPage.test.tsx` (13), and `backend/tests/integration/test_control_center_live.py` (14). The browser check used a stand-in model at 360 and 1280 px.

**QA skills:** as for M11.

**Out of scope for M12:** model routing, resuming tasks, source code, and workflows.

---

## 10. Risks

| Risk | Answer |
|---|---|
| Planted text makes the agent propose something harmful | D2, D4, D7, and before/after values from the server |
| People approve without reading | Short cards, new access listed first and separately, one card per change |
| A small or cheap model uses tools badly | Few tools, clear errors, limits, and the live question set |
| Private configuration goes to a cloud provider | Shown when turning it on; a local model through a custom provider avoids it |
| The phone stops the app in the middle of a change | `system_actions` and the `unknown` state |
| Making existing paths private breaks ordinary agents | Criterion 2 also checks that ordinary agents behave as before |
| `ConsolePage.tsx` is already 1,118 lines | Reuse it with a fixed agent; do not copy it |

## Related Documentation

- [AGENT_CORE.md](AGENT_CORE.md)
- [SECURITY_DESIGN.md](SECURITY_DESIGN.md)
- [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md)
- [QA_ENGINEERING.md](QA_ENGINEERING.md)
