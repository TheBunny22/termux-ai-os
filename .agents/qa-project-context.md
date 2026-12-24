# QA Project Context

Read this file before any QA skill. It records what is true today, with the source of each fact.
Update it in the same change that alters the stack, test setup, CI, or risk areas.

Last checked against the repository: 2026-12-24.

---

## Product

- **Name:** Termux AI OS
- **Type:** Self-hosted, single-installation management platform for AI agents. Not a SaaS product.
- **Description:** Runs inside Termux on an Android device and lets the owner create, run, supervise, and chat with several AI agents from a web dashboard. (Source: `README.md`, `docs/ARCHITECTURE.md`)
- **URLs:** Production: `http://127.0.0.1:8000` on the user's own device, with optional LAN access. Staging: none. Development: frontend `http://127.0.0.1:5173`, which proxies `/api` to the backend on `:8000`. (Source: `frontend/vite.config.ts`, `docs/ANDROID_TERMUX_DEPLOYMENT.md`)
- **Critical user flows:**
  1. First-run setup with a bootstrap token, then login and logout.
  2. Add a provider, save its API key (write-only), test the connection, and pick a model.
  3. Create an agent, grant tools, then start, stop, and restart it.
  4. Chat with an agent: send a prompt, watch the streamed answer, cancel, retry, and return to an older chat.
  5. An agent calls a tool during a run, inside its permissions and limits.
  6. An agent delegates a task to a teammate agent and uses the answer.
  7. Memory from earlier chats is found and used in a new run.
  8. An administrator turns on the Control Center and asks about the app; nobody else can reach it. It proposes a change, and nothing happens until the administrator approves the card.
  9. Upgrade an existing installation without losing data (migrations and backups).

---

## Tech Stack

Versions marked *resolved* were read from the lockfile or the local virtualenv. The others are ranges.

### Frontend
- React 19.3.1, Vite 6.4.6, TypeScript 5.9.3, Mermaid 13.0.0 (*resolved*, `frontend/package-lock.json`).
- Plain CSS with design tokens in `frontend/src/index.css`. No CSS framework and no state library.
- Rules: `design.md`, `.agents/rules/design.md`.

### Backend
- Python 3.11 or later (`backend/pyproject.toml`). CI uses 3.13; this development machine uses 3.14.4.
- FastAPI 0.168.4, Uvicorn 0.58.0, Pydantic 2.14.4, httpx 0.29.0 (*resolved*, `backend/.venv`; `requirements.txt` holds the ranges).
- API styles: REST under `/api/v1`, JSON-RPC 2.0, WebSocket events, and a read-only MCP server at `POST /mcp`. All of them call the same services in `backend/app/services/`.

### Database
- SQLite in WAL mode through Python's `sqlite3`. No ORM and no cache server.
- Numbered SQL migrations with checksums, and a backup before migrating (`backend/app/db/`).

### Agent and provider architecture
- `RunService` runs the agent loop in the control plane: builds context, streams from a provider, executes tool calls, saves results.
- Runs are accepted only for started agents (`mark_started` in `backend/tests/conftest.py`). A run can pause for a person's approval, and schedules start runs by themselves.
- Provider adapters sit behind one interface in `backend/app/providers/` (OpenAI, Gemini, OpenRouter, DeepSeek, Anthropic, NVIDIA, OpenCode, Custom).
- `ToolExecutor` checks permission, arguments, timeout, and output size for every tool call. Tools come from built-ins, plugins, and MCP servers.
- Each started agent also has a supervised worker process for lifecycle and heartbeats. Workers never receive provider keys.
- Agent memory and chat history are stored in SQLite; long chats use a running summary.

### Hosting
- The FastAPI process serves the built `frontend/dist`. Node.js is not needed on the device at runtime.
- No CDN. No external monitoring: evidence comes from `event_logs`, `audit_logs`, and the System page.

---

## Test Stack

### Unit and integration, backend
- pytest 8.4.2 and pytest-asyncio 0.26.0 (*resolved*). Config: `backend/pyproject.toml`.
- `backend/tests/unit/` and `backend/tests/integration/`. Integration tests start the real app in-process through `httpx.ASGITransport`, on a temporary SQLite database.
- Providers are replaced by `httpx.MockTransport` or a scripted stream. No test calls a real model.
- **Two exceptions reach a real provider, only when you set a key:** `test_live_openai_models_if_configured` in `test_providers.py` lists OpenAI models when `OPENAI_API_KEY` is set in the environment, and is skipped otherwise. Unset that variable before a default test run.
- `test_control_center_live.py` asks a real model questions and for changes, only when all three `CONTROL_LIVE_*` variables are set.
- Security tests live inside these two folders, mainly `test_security.py`, `test_path_guard.py`, and `test_security_audit_fixes.py`.

### Unit and component, frontend
- Vitest 5.1.2, React Testing Library 16.3.3, jsdom 31.3.0 (*resolved*). Config: `frontend/vite.config.ts`.
- `frontend/src/test/*.test.tsx`.

### Static checks
- Ruff 0.17.8 (lint and format) and mypy 1.20.2 in strict mode; ESLint and `tsc --noEmit`.

### Not present
- **Browser end-to-end:** none selected yet. Browser checks are manual.
- **Visual regression:** none selected yet. Layout is checked by hand at 360 px and 1280 px.
- **Performance and load:** none selected yet.
- **Coverage measurement:** none configured, so no coverage percentage is known.
- **Live model evaluation:** none selected yet.

### Commands

| Purpose | Command | Run from |
|---|---|---|
| Everything CI runs, except `npm audit` | `python scripts/dev/check.py` | repository root |
| Backend tests | `python scripts/dev/qa_pytest.py [pytest arguments]` | repository root |
| Frontend tests | `npm test` | `frontend/` |
| Frontend build | `npm run build` | `frontend/` |
| QA run with an evidence report | see `docs/QA_ENGINEERING.md` | repository root |

---

## CI/CD

- GitHub Actions, `.github/workflows/ci.yml`: on pull requests and pushes to `main`, one Ubuntu job, Python 3.13, Node 24.
- It runs `npm audit --audit-level=high`, then `scripts/dev/check.py` (lint, format, types, tests, build).
- No test sharding and no saved test artifacts.
- Deployment is manual, onto the user's device, and needs the user's explicit approval. There is no automatic deployment.

---

## Environments

| Environment | What it is | Limits for testing |
|---|---|---|
| Development | Windows 10 or Linux, temporary SQLite in tests | Path, signal, and symlink behaviour differs from Android |
| CI | Ubuntu | Linux, but not Termux |
| Device | Termux from F-Droid on Android, Python, ARM | Limited memory; Android may kill background processes; Rust or C packages may need compiling; no Node.js needed |

- There is no staging system and no shared test server.
- Tests must work offline. A test that needs a real provider, a browser, or a device must say so and must not run by default.

---

## Quality Goals

- **Agreed gate:** every check in `scripts/dev/check.py` passes, and `npm audit` reports no high or critical finding. (Source: `AGENTS.md`, CI)
- **Agreed UI rules:** four states per data view, 4.5:1 text contrast, 44 px touch targets on mobile, no horizontal overflow at 360 px. (Source: `design.md`)
- **Security requirements:** `AGENTS.md` section 3 and `docs/SECURITY_DESIGN.md`. In short: provider keys never leave the backend, no unrestricted shell, tools denied by default, every endpoint authenticated and validated.
- **Coverage target:** unknown; none agreed and none measured.
- **Flakiness and suite duration targets:** unknown; none agreed.
- **Memory budget on the device:** unknown; `docs/TESTING_STRATEGY.md` asks for it to be measured, and no number is recorded.

---

## Risk Areas

"Seen" means the project has a recorded defect there. "Judgement" is a reasoned estimate, not incident data.

| Area | Risk | Impact if it breaks | Basis |
|---|---|---|---|
| Agent run lifecycle: cancel, timeout, crash, stuck runs | Critical | An agent stays blocked or reports a wrong result | Seen: F-01, F-02 in `CHANGELOG.md` |
| Context window, chat history, memory | High | The model answers from wrong or missing history | Seen: F-01, and repeated turns fixed in commit `7966352` |
| Tool permissions and execution limits | High | An agent acts beyond what the owner allowed | Judgement: security boundary |
| Provider keys and secrets | High | Key theft and unexpected spend | Judgement: security boundary |
| Database migrations on an existing installation | High | Loss of the user's data; there is only one copy | Judgement: no central backup exists |
| Provider adapters: streaming, tool calls, error mapping | Medium | Runs fail for one provider | Judgement: mocks can drift from the real API |
| Mobile layout | Medium | Dashboard hard to use on the device itself | Seen: navigation drawer bug in `CHANGELOG.md` |
| Behaviour on real Termux | Medium | Works in development but not on the phone | Judgement: no automated device test |

---

## Team

- QA engineers, developer count, ratio, and release rhythm: unknown; not recorded in the repository.
- In practice, the person or agent making a change also writes and runs its tests. Separate read-only reviewers are defined in `.opencode/agents/`.

---

## Conventions

- **Names:** `backend/tests/{unit,integration}/test_<area>.py`; `frontend/src/test/<Component>.test.tsx`.
- **Reuse before writing:** `backend/tests/conftest.py` and the `_console`, `_run`, and `_wait` helpers in `test_run_reliability.py`.
- **Selectors:** find elements by role and accessible name through React Testing Library. No `data-testid` convention exists.
- **Test data:** every test builds its own data in a temporary directory. Never use real keys, a real `.env`, or a real installation's database.
- **Branches:** feature or fix branches into `main` through a pull request. Agents never push without the user's approval.

---

## Known Testing Limitations

- Real Android and Termux behaviour, memory use, and process killing are only checked by hand (`docs/TESTING_STRATEGY.md` section 4).
- Real provider behaviour is not covered by default. A passing adapter test proves our handling of a recorded shape, not that the live API works.
- Real browser rendering, keyboard focus order, and WebSocket reconnection in a browser are not automated.
- Expected skips: `test_live_openai_models_if_configured` without a key, and `test_s08_workspace_search_skips_symlinks` on Windows without permission to create symlinks (it should run on Linux). The clock-change test for schedules is skipped on Windows, which has no `time.tzset`. Any other skip needs an explanation.
