Implement the following task in Termux AI OS:

[TASK DESCRIPTION]

Follow the permanent AGENTS.md instructions and approved
architecture documents.

EXECUTION PROCESS:

STEP 1 — INSPECT
Inspect relevant files, dependencies and existing behavior.
Check Git status and identify existing modifications.

STEP 2 — PLAN
Identify affected modules, APIs, database changes,
security considerations and acceptance criteria.
Select QA skills and map each acceptance criterion to a test
(AGENTS.md section 8).
Present the implementation plan.

STEP 3 — IMPLEMENT
Implement only the approved task.
Preserve unrelated existing functionality.
Add suitable error handling and tests.

STEP 4 — VERIFY
Run applicable:
- Linting
- Formatting checks
- Type checks
- Unit tests
- Integration tests
- Production build

STEP 5 — BROWSER TEST
Run the application and verify the implemented behavior.
Inspect browser console and failed network requests.

STEP 6 — INDEPENDENT REVIEW
Ask OpenCode's read-only reviewer to inspect the current diff.
Also use the security reviewer for security-sensitive tasks.

STEP 7 — FIX
Validate every reported finding.
Fix confirmed Critical and High findings.
Address applicable Medium findings.
Do not blindly follow speculative recommendations.

STEP 8 — REGRESSION
Rerun the affected test suites and verify the changes.

STEP 9 — REPORT
Provide:
- Implementation summary
- Files changed
- APIs modified
- Database modifications
- Tests executed
- Test results, with the QA summary from docs/QA_ENGINEERING.md section 6
- Review findings and resolutions
- Known limitations
- Remaining risks

STEP 10 — HUMAN APPROVAL
Do not push, deploy or perform destructive operations.
Wait for approval before committing the completed milestone.

Do not claim completion if any required test or verification
step has not actually succeeded.