# Claude Code Plugin & MCP Bridge — Termux AI OS

Connects **Claude Code** to your local **Termux AI OS** instance (`POST /mcp`) to inspect the Control Center, `qh-orchestrator`, specialists, runs, logs, tools, and providers.

## Setup

1. **Enable the inbound MCP server** (in your Termux AI OS backend environment — edit `.env` yourself; agents do not modify `.env`):
   ```bash
   TERMUX_AI_OS_MCP_SERVER_ENABLED=true
   ```
   Restart Termux AI OS (`bash scripts/termux/stop.sh && bash scripts/termux/start.sh`).

2. **Create a revocable API token** in the dashboard (**Settings → API Tokens**):
   - Give it a label such as `claude-mcp`.
   - For read-only inspection via MCP: grant `system:read`, `agents:read`, `tools:read`.
   - If you also want `/qh` to trigger runs on `qh-orchestrator`: add `runs:execute`.

3. **Export the token in your shell** (never commit or paste into chat):
   ```bash
   export TERMUX_AI_OS_MCP_TOKEN="your-generated-token"
   ```

4. **Register in Claude Code:**
   ```bash
   claude mcp add --transport http termux-ai-os http://127.0.0.1:8000/mcp \
     --header "Authorization: Bearer $TERMUX_AI_OS_MCP_TOKEN"
   ```
   Or load this directory as a plugin (`integrations/claude-plugin/`).

## Available MCP Tools (17 read-only tools already in `backend/app/api/mcp/tools.py`)
`system_overview`, `system_info`, `system_metrics`, `agents_list`, `agent_get`, `agent_processes`, `agent_runs_list`, `agent_run_get`, `agent_messages_list`, `providers_list`, `provider_models`, `plugins_list`, `mcp_servers_list`, `tools_list`, `tool_history`, `logs_query`, `ponytail_status`.

## Security Boundaries (Intentionally Enforced)
- **Tier 1 is read-only by default.**
- **Developer Mode (Tier 2):** Off by default. Enable **locally only** before starting the server:
  ```bash
  export DEV_MODE=true
  bash scripts/termux/stop.sh && bash scripts/termux/start.sh
  ```
  Disable anytime by unsetting `DEV_MODE` (or setting `DEV_MODE=false`) and restarting. Auto-expires after **60 minutes**.
- **OAuth 2.1 (Claude custom connector):** Discovery endpoints are live at `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server` (PKCE `S256`, dynamic registration at `/oauth/register`, consent at `/oauth/authorize`, token exchange at `/oauth/token`). Dynamic OAuth clients persist across restarts in `secrets/oauth_clients.json` (`0600`). Unauthenticated `POST /mcp` returns `401` with `WWW-Authenticate` metadata.
- **Static env token (restart-proof `/mcp` auth):** Your existing `TERMUX_AI_OS_MCP_TOKEN` in `backend/.env` (or an optional `TERMUX_AI_OS_MCP_STATIC_TOKEN` override) authenticates `POST /mcp` directly with `Authorization: Bearer <token>` across restarts (never commit or paste into chat).
- **Inspect connected tools & Dev Mode status:** Call `GET /api/v1/mcp/dev-status` (or open the **Plugins & Tools** page in the dashboard) to view `dev_mode_active`, `remaining_seconds`, `dev_branch`, `last_checkpoint`, `auth_methods`, `command_allowlist`, `tier1_tools` (17), and `tier2_tools` (19).
- **To reconnect Claude custom connector:** Remove the old connector (or re-authorize), point it at `<your-url>/mcp`, approve the requested scopes (`dev:read`, `dev:write`, etc.) in the admin consent screen, and refresh tools.
- **Blocked files & self-protection:** `.env`, keys, tokens, credentials, `~/.ssh`, SQLite DB files, and auth/allowlist/dev-mode/audit source files cannot be read/written or self-modified by Tier 2 tools.
- **No automatic `git push` tool:** Per `AGENTS.md` §3.4 and QuantumHare Company rules §8 row 9, every `git push` / PR requires explicit owner approval in chat for that single action.
- **No secrets exposed:** Responses pass through `redact_mapping` / `redact_text`, and every Tier 2 write/command logs to `dev_mcp_audit.jsonl`.
