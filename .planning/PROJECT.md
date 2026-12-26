# Project: Termux AI OS

Self-hosted AI agent runtime for Android/Termux (FastAPI backend, React frontend). See `AGENTS.md` and `docs/ARCHITECTURE.md`.

## Status

Parked: maintenance only (root `Documents\Bunny\AGENTS.md` §2). **Exception, owner-approved 2026-12-26:** port the QuantumHare agent team (four `qh-*` agents plus the orchestrator) into the app as importable agent blueprints. No other new work is in scope.

## Constraints

- Repo `AGENTS.md` wins on stack and commands.
- No `git push`, deploy or secret handling by agents (OpenCode permissions already block push).
- Importing skills into the app counts as installing skills: owner approves each one (root U22).
- Prefer data (blueprint JSON, skill folders) over new backend code.
