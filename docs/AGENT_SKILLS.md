# Agent Skills

A skill is a folder of written instructions an agent can load when a task calls for it. Skills are text only: the control plane reads the files and never runs them.

## Adding a skill

1. Create `$TERMUX_AI_OS_DATA_DIR/skills/<skill-name>/SKILL.md`. Skills shipped with the app live in `backend/app/skills/`.
2. In the dashboard, open **Skills** and select **Scan for Skills**.
3. Select **Review**, read the instructions, then **Approve & Enable**.
4. Open the agent's details page and switch the skill on under **Skills**.

```markdown
---
name: release-notes
description: Use when the user asks for release notes or a changelog entry.
---

Group changes into Added, Changed and Fixed...
```

- `name` must match the folder name: lowercase letters, digits and `-`, up to 64 characters.
- `description` tells the model when to use the skill. Only flat text values are supported in the metadata block, including folded (`>-`) values.
- Extra UTF-8 text files can sit beside `SKILL.md`. Limits are 200 files and 5 MB per skill; symbolic links are rejected.
- If a user skill has the same name as a bundled one, the bundled one is used.

## How agents use skills

1. `RunService` adds the name and description (up to 300 characters) of each assigned, enabled skill to the system prompt.
2. When a task matches, the model calls the read-only `skill_load` tool with `skill`, and optionally `file` and `offset`.
3. The tool returns up to 12,000 characters. `next_offset` is set when there is more to read.

Each `skill_load` call uses one of the agent's tool steps. The model must support tool calling.

## Safety rules

- **Off by default:** new skills are disabled, and only an `admin` can approve or assign them.
- **Approval covers exact content:** approval sends the SHA-256 fingerprint of the reviewed files and is refused if they have changed.
- **Changes revoke approval:** the fingerprint is checked on every load. A mismatch disables the skill until it is reviewed again. Upgrading the app can therefore disable a bundled skill whose files changed.
- **No extra permissions:** assigning a skill grants the agent `skill_load` and nothing else. Any other tool named in a skill still needs its own grant. Removing the last skill removes the `skill_load` grant.
- **Confined reads:** an agent can read only skills assigned to it, and only files inside that skill's folder.

Approved skill text can influence everything the agent does with the tools it already has, so review skills from other people carefully.

## Code map

| Module | Responsibility |
|---|---|
| `backend/app/core/skill_loader.py` | Validate, fingerprint, and read skill folders |
| `backend/app/services/skill_service.py` | Discovery, approval, assignment, prompt list, loading |
| `backend/app/tools/builtins/skills.py` | `skill_load` tool |
| `backend/app/api/rest/skills.py` | REST routes (JSON-RPC uses the same service) |
| `frontend/src/features/skills/SkillsPage.tsx` | Review and approval page |
| `frontend/src/features/agents/AgentSkillsSection.tsx` | Per-agent assignment |

See [API_SPECIFICATION.md](API_SPECIFICATION.md) and [DATABASE_DESIGN.md](DATABASE_DESIGN.md) for endpoints and tables.
