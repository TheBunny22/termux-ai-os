# Requirements: QH team port (v1)

- **QHP-01**: A converter turns each `Documents\Bunny\.claude\agents\qh-*.md` and `harness\orchestrator.md` into an `AgentBlueprint` v1 JSON that validates against `backend/app/schemas/blueprints.py`.
- **QHP-02**: Each blueprint's `system_prompt` is ≤16,000 characters, is self-contained (no reads of Windows paths) and embeds the root §8 approval rules (send, price, deploy, push and the rest).
- **QHP-03**: Claude Code tools map to app tools by a fixed table; tools with no app equivalent (Bash, PowerShell) are listed as gaps in the blueprint description and a gap report, never silently dropped.
- **QHP-04**: The orchestrator blueprint delegates to the four specialists with `agent_delegate`, by slug.
- **QHP-05**: Only owner-approved skills are copied into the app's user skills folder, each passing `load_skill_package`; none is approved inside the app automatically.
- **QHP-06**: All five agents import into a running app through `POST /agents/import` with no unexpected warnings.
- **QHP-07**: The 25 evaluation cases are re-run in the app on a Claude provider and one other provider; scores and the gap report are recorded.
