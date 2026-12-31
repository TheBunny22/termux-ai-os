---
description: Inspect Termux AI OS and send a bounded task to qh-orchestrator or Control Center
---

Inspect Termux AI OS using the `termux-ai-os` MCP tools (`system_overview`, `agents_list`, `agent_runs_list`, `logs_query`).

When the user asks to run a task on `qh-orchestrator` or `termux-system-admin`:
1. Confirm the agent is running via `agents_list`.
2. Send the prompt via the authenticated REST API (`POST /api/v1/agents/{agent_id}/runs`) using `TERMUX_AI_OS_MCP_TOKEN` from the environment — never print or hardcode the token.
3. File edits must stay inside each agent's isolated workspace (`workspace.read_file`, `workspace.write_file`, `workspace.apply_patch`) or Claude Code's own local repo working directory.
4. **Never** run `git push`, edit `.env`, deploy, or perform destructive actions without the owner's explicit approval in chat for that specific action.
