---
name: termux-ai-os-system
description: >-
  How Termux AI OS is built and where everything is. Use when the administrator asks how the app
  works, where to change something, why an agent fails or repeats itself, whether the app can do
  something, or wants an agent created or improved.
---

# Termux AI OS System Knowledge

Checked against app version 0.5.0. Live facts such as counts, names, and settings are not in this
file: read them with the `system.*` tools.

## Where to change what

| To do this | Page |
|---|---|
| Create, copy, start, stop, or delete an agent; its instructions, model, limits, tools, files, and schedules | `/agents` |
| Chat with an agent, stop a task, see its steps | `/console` |
| See what an agent remembers and how full its context is | `/memory` |
| Add an AI provider, save its key, test it | `/providers` |
| Read and approve skills | `/skills` |
| Turn plugins on after a review | `/plugins` |
| Connect MCP servers and save their secrets | `/mcp` |
| Logs, and who changed what | `/logs` |
| Memory, disk, and platform | `/system` |
| Daily token limit, web search key, API tokens, sessions, backups | `/settings` |
| Watch one agent work, step by step | `/workflows` |
| This chat, its model, and the changes it proposed | `/control` |

## Changes from this chat

Each change tool only proposes. The administrator sees a card on `/control` and approves or refuses
it there within 24 hours. A newer proposal from the same tool for the same target replaces the card.
If the target changed in the meantime, nothing is done and a new proposal is needed. Most changes
have an Undo on that page. `system.changes` shows the outcome.

| Wish | Tool |
|---|---|
| New agent | `system.create_agent`, then `system.test_agent`, then `system.control_agent` |
| Instructions, provider, model, limits, context, or memory settings | `system.update_agent` |
| Tools and skills of an agent | `system.agent_access` |
| Start, stop, restart, disable, or enable an agent | `system.control_agent` |
| Name, default model, or on and off of a provider | `system.update_provider` |
| A tool on or off for all agents, or a plugin, MCP server, or skill off | `system.update_extension` |
| One memory | `system.update_memory` |
| App settings | `system.update_settings` |

Only on their own page: deleting an agent, schedules, files, keys, a provider's address, adding or
turning on plugins, MCP servers, and skills, users, API tokens, backups, and approvals of a running
task.

## A reliable agent

- One job, written in the instructions together with the expected result and what to do when it
  cannot finish.
- Only the tools for that job. Each added tool gives more ways to go wrong.
- `loop.ask_before` at `medium`, so a person confirms tools that change something.
- Limits that fit the job: rounds, tool calls, time, and tokens. Judge them by its real tasks in
  `system.runs`, not by guessing.
- A test task before it is started, and its real result, good or bad, in the report.

## How a task runs

1. A person, a schedule, or another agent starts it. The agent must be started first.
2. The app collects the instructions, the approved skills, matching memories, a summary of older
   messages, and recent messages, and fits them into the agent's context size.
3. The model answers or asks for a tool. The app runs a tool only if an administrator granted it to
   this agent. If the agent is set to ask first, it waits up to 10 minutes for a person.
4. Steps 2 and 3 repeat until there is an answer or a limit is reached: rounds, tool calls, time,
   tokens per task or day, the same call repeated, failures in a row, or no progress.

A restart ends running tasks. "Recover" starts the same request again from the beginning.

## Finding the cause of a problem

| What the administrator sees | Look at |
|---|---|
| "Start ... first" | `system.agents`: the agent is stopped or turned off |
| Every task fails at once | `system.providers`: no key saved, provider off, or last test failed |
| Repeats itself or stops early | `system.runs` with `run_id`: which limit ended it, which tool kept failing |
| Forgets earlier messages | `system.agents`: context size, history budget, and memory settings |
| Never uses a tool | `system.agents`: not granted. `system.extensions`: off or not connected |
| Token limit reached | `system.agents` for the agent's limit, `system.status` for the daily limit of all agents |
| Agent crashes | `system.agents`: recent processes. `system.logs` with level `error` |

Report the cause together with its evidence: the run, the log entry, or the setting.

## What the app does not have

- A workflow engine or workflow editor. `/workflows` only shows one agent's fixed steps.
- Automatic choice of a model, or switching to another provider after a failure.
- Tools for agents to run commands, or to read or change the app's own code.
- Tasks that continue after a restart.
- Prices of models.

## More detail

Search with `system.docs`. Useful files: `docs/AGENT_CORE.md` (context, memory, limits),
`docs/AGENT_CONFIGURATION.md` (every setting), `docs/AGENT_TOOLS.md` (tools),
`docs/AGENT_SKILLS.md`, `docs/SECURITY_DESIGN.md` (roles and permissions),
`docs/ANDROID_TERMUX_DEPLOYMENT.md` (install and upgrade), and `docs/API_SPECIFICATION.md`.
