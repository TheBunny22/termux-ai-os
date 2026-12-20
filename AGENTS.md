# AGENTS.md — Termux AI OS

Mandatory engineering rules for **Termux AI OS**, an Android-hosted multi-agent AI management platform.

Every rule in this document is **mandatory** for every development task in this repository.

---

## 1. Repository Layout

- `frontend/` — React, TypeScript, and Vite web dashboard.
- `backend/` — Python and FastAPI backend, API/RPC layer, provider gateway, tool registry, database layer, and agent runtime supervision.
- `docs/` — Project documentation (architecture, API contracts, setup instructions, milestones).
- `scripts/` — Helper and automation scripts.
- `.agents/rules/` — Additional agent development rules.
- `.opencode/agents/` — Specialized reviewer agent definitions (e.g., code reviewer, security reviewer).
- `opencode.jsonc` — Agent instruction wiring and shell permission policy (this file is loaded via `instructions`).

---

## 2. Architecture & Modularity

1. **Technology Stack**
   - **Frontend:** React, TypeScript, and Vite.
   - **Backend:** Python and FastAPI.
   - **Database:** SQLite initially (keep data access isolated so migrations or alternate backends remain feasible).
   - **Agent runtime:** Independently supervised agent processes.
   - **Communication:** REST API, WebSocket, and JSON-RPC 2.0.
   - **Model providers:** Adapter-based architecture.
   - **Plugins and MCP:** Extensible tool registry.

2. **Logical Independence**
   - Keep the **frontend**, **backend**, **provider gateway**, and **agent runtime** logically independent with clear, typed interfaces/contracts between them.
   - Do not leak internal implementation details across layer boundaries.

3. **Single Source of Business Logic**
   - REST and JSON-RPC 2.0 handlers must call the **same internal services**.
   - Never duplicate business logic across transport layers (REST, WebSocket, JSON-RPC 2.0).

4. **Typing**
   - Use explicit, typed TypeScript interfaces/types on the frontend.
   - Use Python type hints throughout the backend (request/response schemas, services, adapters, runtime interfaces).

5. **Maintainable Modules**
   - Build small, modular, maintainable components and services.
   - Avoid giant files, duplicated services, and hardcoded application data.

---

## 3. Security Rules

1. **Secrets & Provider API Keys**
   - **Never** place provider API keys or other secrets in:
     - Frontend code
     - Browser storage (`localStorage`, `sessionStorage`, cookies accessible to JS, IndexedDB)
     - Frontend environment variables (e.g., `VITE_*`)
     - API responses or logs

2. **Restricted Execution (No Unrestricted Terminal)**
   - **Never** expose unrestricted terminal/shell execution through dashboard APIs, WebSocket streams, or JSON-RPC methods.
   - All agent/tool execution must go through:
     - Registered tools (via the extensible tool registry / MCP / plugins)
     - Explicit permission checks
     - Restricted working directories
     - Execution controls (e.g., timeouts, resource/output limits, cancellation)

3. **Backend Endpoint Hardening**
   - Every backend endpoint (REST, WebSocket, and JSON-RPC) must enforce:
     - Strict input validation
     - Authentication
     - Authorization where required
     - Consistent, structured error handling (never leak stack traces or secrets)

4. **Protected Actions (Explicit Approval Required)**
   - **Never** perform any of the following without **explicit user approval**:
     - Modifying `.env` files
     - Exposing secrets or credentials
     - Deploying to Android / Termux devices
     - Pushing Git changes (`git push` is denied in `opencode.jsonc`)
     - Performing destructive operations (deleting data, dropping tables, force resets, overwriting user work)

---

## 4. UI & UX State Handling

- Every frontend feature and data-driven view must explicitly handle all four states:
  1. **Loading**
  2. **Empty**
  3. **Success**
  4. **Error**

---

## 5. Development Workflow

1. **Inspect Before Editing**
   - Before modifying code, inspect the existing architecture, affected files, and dependencies.

2. **Preserve Existing Functionality**
   - Do not silently remove, disable, or break existing functionality.

3. **Strict Milestone Scope**
   - Implement **only** the currently assigned milestone.
   - Do not silently start future phases or add speculative features.

4. **Documentation**
   - Maintain documentation in `/docs`.
   - Update `/docs` whenever architecture, API contracts, or setup instructions change.

---

## 6. Testing & Verification

1. **Write Meaningful Tests**
   - Add unit and integration tests for meaningful features, covering happy paths, validation, permissions, and error cases.

2. **Run Checks After Implementation**
   - After implementation, run all applicable:
     - Linting
     - Type checks
     - Tests
     - Production builds

3. **Honest Reporting**
   - **Never** claim a test, check, or build passed without actually running it and verifying its output.
   - If a tool, command, or check cannot be run (e.g., missing toolchain or not yet configured), explicitly report it under **Unresolved Issues**.

---

## 7. Required Task Completion Report

Every completed task must end with a concise report containing all six sections:

1. **Changed files** — Files created, modified, or deleted.
2. **Features implemented** — Summary of what was built or updated.
3. **Commands executed** — Exact commands run during inspection/verification.
4. **Test results** — Actual pass/fail/skipped outcomes (or explicitly state if no tests exist/ran).
5. **Unresolved issues** — Blockers, missing tools, warnings, or open questions.
6. **Suggested next step** — One clear, scoped recommendation for the next milestone/task.
