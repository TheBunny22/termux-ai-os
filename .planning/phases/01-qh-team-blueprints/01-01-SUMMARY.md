---
phase: 01-qh-team-blueprints
plan: 01
status: complete
completed: 2026-12-26
requirements: [QHP-01, QHP-02, QHP-03, QHP-04]
---

# 01-01 Summary: converter, five blueprints, unit test

## Changed files (all created)
- `scripts/quantumhare/convert_agents.py`
- `integrations/quantumhare/tool_map.json`
- `integrations/quantumhare/blueprints/qh-{orchestrator,business-solutions,engineering-lead,principal-architect,quality-platform}.json`
- `integrations/quantumhare/GAPS.md`
- `backend/tests/unit/test_qh_blueprints.py`
No backend app code changed.

## What was done
- Each blueprint = app preamble (no commands; files only in own workspace; NOT RUN rule) + adapted agent text + root `AGENTS.md` §1, §2, §7, §8, §9, §10 under "## Company rules". Prompt sizes 11,850–12,751 of 16,000.
- Tools mapped by `tool_map.json`; Bash/PowerShell have no app tool and are stated in the description and `GAPS.md` (engineering, quality).
- Orchestrator rewritten for the app: Claude Code delegation modes and `harness/` log paths replaced by `agent_delegate` by slug and memory records.
- `GAPS.md` lists 48 skill ids for plan 01-02 and every path the agents mention that the app cannot open.

## Deviations from the plan
- Approvals are embedded as root §8 itself (`### 8. Human approval boundaries`) instead of a separate "## Approvals" heading; the test checks for it.
- Skill ids keep the plugin prefix with ':' → '-' (`engineering:debug` → `engineering-debug`) so `engineering:code-review` and bundled `code-review` stay distinct.
- Created git-ignored `backend/.venv` from `requirements-dev.txt` to run checks (pytest was not installed).

## Commands executed
- `backend/.venv/Scripts/python.exe scripts/quantumhare/convert_agents.py --agents-dir C:/Users/Asus/Documents/Bunny/.claude/agents --root-agents C:/Users/Asus/Documents/Bunny/AGENTS.md --orchestrator C:/Users/Asus/Documents/Bunny/harness/orchestrator.md --out integrations/quantumhare` (run twice; byte-identical)
- `python -m pytest tests/unit/test_qh_blueprints.py` · `python -m pytest tests` · `python -m pytest tests/unit`
- `python -m ruff check|format` and `python -m mypy` on the two new Python files

## Test results
- New test: PASS (10 passed)
- Full backend suite: PASS (274 passed, 6 skipped), run before the final lint-only edits; unit suite re-run after them: PASS (75 passed, 1 skipped)
- ruff check, ruff format, mypy strict on new files: PASS
- Frontend checks: NOT APPLICABLE (no frontend change)
- QA skills from `.skills/qa-skills`: NOT RUN — the submodule is empty and fetching it is a network download not requested.

## Unresolved issues
- `scripts/quantumhare/` is outside backend's ruff/mypy `src`, so `scripts/dev/check.py` will not lint it; it was checked by hand.
- Not yet proven in a running app (plan 01-03).
- Several named skills are Claude Code built-ins (`code-review`, `security-review`, `simplify`) with no SKILL.md to copy.

## Next step
Owner picks the skill list for plan 01-02.
