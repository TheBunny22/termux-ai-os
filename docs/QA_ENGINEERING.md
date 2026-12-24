# QA Engineering

How testing is chosen, done, and proven in this project. The mandatory rules are in [AGENTS.md](../AGENTS.md) section 8. Project facts are in [.agents/qa-project-context.md](../.agents/qa-project-context.md). Test suites by area are in [TESTING_STRATEGY.md](TESTING_STRATEGY.md).

The testing know-how comes from [QA Skills by Petr Kindlmann](https://github.com/petrkindlmann/qa-skills) (MIT), 50 instruction files that agents read when needed.

---

## 1. Where things are

| Item | Location |
|---|---|
| QA Skills, unmodified, pinned to v3.7.0 | `.skills/qa-skills` (Git submodule) |
| One skill | `.skills/qa-skills/skills/<name>/SKILL.md` |
| Project facts for all skills | `.agents/qa-project-context.md` |
| Checks for the QA runner | `qa.config.json` |
| QA runner reports (not committed) | `qa-results/` |

### Get the skills after cloning

```bash
git submodule update --init .skills/qa-skills
```

The app does not need this folder. CI, `scripts/dev/check.py`, and a Termux installation all work without it. If the folder is empty and cannot be fetched, still follow section 8 of `AGENTS.md`, and report the skill reading as `BLOCKED`.

### How each agent finds the skills

| Agent | How |
|---|---|
| Any agent that reads `AGENTS.md` | Section 8 tells it which files to read. This does not depend on skill discovery. |
| Antigravity | `.agents/skills.json` adds the skills folder. |
| OpenCode | `skills` in `opencode.jsonc` adds the skills folder. |

A skill being listed does not mean it was used. Read the file, then do the work.

### Update to a newer version

```bash
git -C .skills/qa-skills fetch --depth 1 origin tag vX.Y.Z
git -C .skills/qa-skills checkout vX.Y.Z
git add .skills/qa-skills
```

Read `VERSIONS.md` in that folder first, then run the QA runner once, and update the version in this file. Never edit files inside `.skills/qa-skills`.

---

## 2. Process

```mermaid
flowchart TD
    A[Requirement] --> B[Project context and workflow]
    B --> C[Use-case analysis]
    C --> D[Architecture and impact]
    D --> E[Risk assessment]
    E --> F[Select QA skills]
    F --> G[Feature test plan]
    G --> H[Implementation design]
    H --> I[Test design and creation]
    I --> J[Development]
    J --> K[Unit and component tests]
    K --> L[Integration and API tests]
    L --> M[End-to-end and regression checks]
    M --> N{Quality gates passed?}
    N -->|No| O[Reproduce, diagnose, fix]
    O --> K
    N -->|Yes| P[Code and security review]
    P --> Q[Release readiness]
    Q --> R[Deployment, with user approval]
    R --> S[Check on the device]
    S --> A
```

This adds to the existing workflow files and does not replace them:

| Workflow file | QA steps inside it |
|---|---|
| `.agents/workflow/plan-feature.md` | Requirement to feature test plan |
| `.agents/workflow/impliment-feature.md` | Test creation to regression |
| `.agents/workflow/debug-fix.md` | Reproduce, regression test, fix |
| `.agents/workflow/pre-release-audit.md` | Release readiness |

Stop after two failed repair attempts on the same failure, and report what is blocking.

---

## 3. Choose skills from the use case

First work out who uses the change, what they do, what data and permissions it touches, how it can fail, and what else depends on it. Then pick. Most tasks need one to three skills. This table is a starting point, not a limit.

| The change involves | Read |
|---|---|
| New feature, tests from acceptance criteria | `ai-test-generation`, `test-planning` |
| Isolated logic in Python or TypeScript | `unit-testing` |
| REST, JSON-RPC, WebSocket, or MCP behaviour | `api-testing` |
| A request or event shape that both sides depend on | `contract-testing` |
| Migration, query, stored data, backup | `database-testing`, `test-data-management` |
| Agent loop, delegation, prompts, tool selection | `ai-system-testing`, `unit-testing` |
| Tool or MCP permissions and limits | `ai-system-testing`, `api-testing`, `security-testing` |
| Memory, chat history, context window | `ai-system-testing`, `database-testing`, `unit-testing` |
| Provider adapter | `api-testing`, `service-virtualization`, `unit-testing` |
| React screen or user journey | `unit-testing` for components, `playwright-automation` for browser journeys |
| Layout or redesign | `accessibility-testing`, `visual-testing` |
| Mobile and Android browser use | `mobile-testing`, `cross-browser-testing` |
| Login, keys, SSRF, paths, other security fix | `security-testing` |
| Slow or memory-hungry behaviour | `performance-testing` |
| Restart, crash, lost network | `chaos-engineering` |
| Bug report | `bug-reproduction`; `ai-bug-triage` when there are many failures |
| Test that fails only sometimes | `test-reliability` |
| CI change | `ci-cd-integration` |
| Release | `release-readiness` |
| Reviewing tests someone wrote | `ai-qa-review` |
| Too many, duplicate, or outdated tests | `test-suite-curation`, `coverage-analysis` |
| Using logs and events to find missing tests | `observability-driven-testing` |

Foundation skills:

- `qa-project-context` when the context file needs an update.
- `risk-based-testing` when it is unclear what matters most.
- `test-strategy` for changes to the overall approach, not for one feature.
- `qa-start` is for projects with no QA. This project is past that point, so do not run it per feature.
- `qa-do` only when nothing above fits.

Not relevant to this product today: `payment-testing`, `email-testing`, `analytics-tracking-testing`, `compliance-testing` (cookie consent), and `cypress-automation`.

---

## 4. Plan in proportion

| Size | Plan |
|---|---|
| Trivial: text, comment, small style fix | One line saying which check covers it |
| Normal: one area, clear behaviour | The coverage table, in the task report |
| Large or risky: several areas, stored data, security, agent behaviour | All parts below, agreed before coding |

1. **Functional context:** user, use case, acceptance criteria, out of scope.
2. **Technical context:** components, APIs, tables, providers, permissions.
3. **Test context:** valid, invalid, and boundary inputs; expected outputs and errors; timeout, retry, and cancellation; saving and recovery; security; regression impact.
4. **Coverage table:**

| Acceptance criterion | Test case | Test type | Result |
|---|---|---|---|

`Result` starts as `NOT RUN` and changes only after the test has been executed and its output read.

---

## 5. Termux rules for tests

- Use the frameworks already installed: pytest, httpx, Vitest, React Testing Library. Upstream examples often use Playwright, Testcontainers, k6, or promptfoo. None of these is installed here, and adding one needs a reason and the user's agreement.
- Test SQLite with a real temporary database, not a mock.
- Keep these groups apart, and say which one a result belongs to:

| Group | Runs by default | Example |
|---|---|---|
| Local, repeatable | Yes | Everything in `scripts/dev/check.py` |
| Real external API | No | A live provider key |
| Real browser | No | A journey at 360 px |
| Real device | No | Memory use in Termux |

- Default tests must pass offline and must not need much memory.
- Never use real keys, a real `.env`, or the database of a real installation.

---

## 6. Quality gates and evidence

Allowed statuses:

| Status | Meaning |
|---|---|
| `PASS` | It ran and met the expectation |
| `FAIL` | It ran and did not |
| `BLOCKED` | It could not run; say why |
| `NOT RUN` | It could run but did not; say why |
| `NOT APPLICABLE` | It does not concern this change; say why |

Also keep these four apart: proposed (an idea), authored (a file exists), executed (it ran), verified (the output was read and supports the claim).

- A test file that was only written is not proof.
- A mocked provider is not a working provider.
- A pass on a second try does not erase the first failure. Report both.
- A skipped test is not a pass.
- A new regression test counts once it has been seen to fail without the fix.

Put this inside the six-section report that `AGENTS.md` section 7 requires, under **Test results**:

```markdown
QA: <feature> — <PASS | FAIL | BLOCKED>
- Use cases:
- Skills read:
- Test files:
- Commands:
- Counts: passed / failed / skipped / blocked
- Regression checked:
- Security and performance: <result or NOT APPLICABLE, with reason>
- Not covered, and remaining risk:

| Acceptance criterion | Test case | Test type | Result |
|---|---|---|---|
```

---

## 7. QA runner (optional)

The skills folder includes a small command-line tool that runs the checks in `qa.config.json` and writes an HTML report with evidence. It needs Node.js 24 or later. It does not call a model, install packages, or fix code.

```bash
# See which skills and checks it suggests. Runs nothing.
node .skills/qa-skills/scripts/qa.mjs plan --project . --goal "Check agent delegation"

# Run the checks and write a report to qa-results/
node .skills/qa-skills/scripts/qa.mjs run --project . --goal "Check agent delegation"
```

- `npm ci` in the skills folder is not needed for this. It is only needed for the runner's own `--url` browser check, which also needs a Chromium download. Neither is installed.
- Exit code `0` is a pass, `1` a failure, and `2` blocked or incomplete. **A run with any skipped test ends as incomplete.** Read which test was skipped, and never delete the test to get a green result.
- The backend unit check leaves out one test, `test_live_openai_models_if_configured`, because it contacts OpenAI with a real key. Report it as `NOT RUN` unless the user asks for it.
- On Windows without permission to create symlinks, one integration test is skipped, so a full run there ends as incomplete even when nothing failed. Linux does not have this limit.
- Its skill suggestions come from keywords in the goal. Section 3 of this file decides.
- Lint, format, types, and build are not in `qa.config.json`, because the runner only accepts test reports as proof. Run `python scripts/dev/check.py` for those. It stays the required gate.
- Do not run the upstream `init --wire-agent` command here. It would write a second set of rules, with a path from one computer, into `AGENTS.md`.
- It is meant for a development machine. It has not been tried on Termux.

---

## 8. Agent roles

All roles follow the same rules. None gets extra permissions from this document.

| Role | QA duty |
|---|---|
| Frontend, backend, full-stack, database, API integration, AI agent development | Plan, write, and run the tests for their own change |
| Code review (`.opencode/agents/reviewer.md`) | Compare tests with the acceptance criteria. Read-only: never edits or runs anything |
| Security review (`.opencode/agents/security-reviewer.md`) | Check security coverage. Read-only: never edits or runs anything |
| Testing and QA | Run the gates, keep the evidence and the context file correct |
| Research only | Read and report. Gets no edit, shell, or development access |
