---
phase: 01-qh-team-blueprints
plan: 02
status: complete
completed: 2026-12-26
requirements: [QHP-05]
---

# 01-02 Summary: approved skills staged

## Decision
Owner chose "All 44 copyable" (U22). Applied as **43**: `dataviz` has no SKILL.md on this PC. Not copyable (left out of the blueprints): `anthropic-skills-deep-research`, `code-review`, `security-review`, `simplify`, `dataviz`.

## Changed files
- Created `integrations/quantumhare/skills/APPROVED.md`, `scripts/quantumhare/stage_skills.py`, `backend/tests/unit/test_qh_stage_skills.py`
- Modified `scripts/quantumhare/convert_agents.py`, `integrations/quantumhare/tool_map.json` (`skills_without_files`), regenerated blueprints and `GAPS.md`
- Outside the repo: 43 skill folders in `C:\Users\Asus\.local\share\termux-ai-os\skills` (the app's `skills_dir` on this PC)

## What was done
- Sources: `C:\Users\Asus\.claude\skills` (33) and the engineering plugin's `skills/` (10, renamed `engineering-<name>`; the copy's `name:` line is rewritten to match, as the loader requires).
- Every copy passes `load_skill_package`. The script makes no HTTP call; all 43 stay disabled until approved in the Skills screen.
- 3 skills include Python helper files (`boring-marketing-find-local-clients`, `i18n-localization`); the app only reads skill files, never runs them.

## Deviation
- Blueprints now leave out the 5 fileless skills, so plan 01-03's import should warn only about skills awaiting approval.

## Commands executed
- `backend/.venv/Scripts/python.exe scripts/quantumhare/stage_skills.py --source C:/Users/Asus/.claude/skills --source engineering=<engineering plugin>/skills` (trial into %TEMP%, then the app folder)
- pytest on `tests/unit`, ruff check/format, mypy strict on new files

## Test results
- Staging: PASS (43 staged, 0 failed; re-loaded 43/43)
- `tests/unit`: PASS · ruff, mypy: PASS
- In-app approval: NOT RUN (owner action)

## Next step
Owner approves the 43 skills in the app and sets up plan 01-03 (running app, token, two providers).
