---
name: arca-feature-authoring
description: Structured multi-phase workflow for planning, implementing, testing, and shipping new features or fixes in Arca (FastAPI/DynamoDB backend, React/Vite PWA, Remote & Local MCP, CDK infra). Use when implementing an Arca feature request, DevJob, or GitHub issue.
---

# Arca Feature Authoring Workflow

Follow these phases in order for every feature or fix in Arca. Read `AGENTS.md` before starting.

## Phase 1: Rationale & Feasibility (DEFINE)
1. **Extract the "Why" and Scope:** Understand the user goal, affected modules (`backend`, `frontend`, `mcp`, `infra`, `worker`), and non-goals.
2. **Check Protected Paths:** Verify whether the request touches protected security/infra files (`infra/stacks/oidc_stack.py`, `.github/workflows/deploy.yml`, `backend/app/deps.py`, `backend/app/modules/oauth.py`, `backend/app/modules/vault.py`). If yes and not explicitly authorized, stop and surface the requirement in the plan.
3. **Inspect Existing Patterns:** Read neighboring modules and tests before designing new schemas or routes so naming, DynamoDB keys, and error semantics stay consistent.

## Phase 2: Plan & Acceptance Criteria (PLAN)
Produce a concise Markdown plan covering:
- **Rationale:** 1–2 sentences on why this change matters.
- **Interface / Data Contract:** REST endpoints, DynamoDB key patterns, Pydantic models, MCP tool signatures, or UI components.
- **File Checklist:** Exact files to add or modify.
- **Acceptance Criteria:** Concrete, testable assertions (e.g., "`POST /api/v1/...` returns 201 and persists under `HH#<id>`", "Remote and local MCP both expose tool X").
- **Verification Plan:** Exact test/lint commands to run.

If running in `plan_first` mode (planning phase only), **do not edit code** — return only the structured Markdown plan for user approval.

## Phase 3: Incremental TDD Implementation (BUILD & VERIFY)
1. **Branching:** Work on a dedicated branch (`feat/<slug>` or `fix/<slug>`), never directly on `main`.
2. **Incremental Implementation:**
   - Define Pydantic models / TypeScript types first.
   - Implement backend logic + unit tests (`backend/tests/`).
   - Keep remote (`backend/app/modules/mcp_remote.py`) and local (`mcp/arca_mcp/server.py`) MCP tools in sync if adding/changing tools.
   - Implement frontend components + `vitest` tests if UI changes are in scope.
3. **Verification Loop (Self-Correct Until Green):**
   Run the exact CI gates locally:
   ```bash
   cd backend && uv run ruff check . && uv run pytest -v
   cd frontend && npm run lint && npm run typecheck && npm test && npm run build
   cd worker && uv run ruff check . && uv run pytest -v   # if worker touched
   ```
   Fix all failures iteratively until every check passes with zero warnings/errors.

## Phase 4: Self-Review & PR Audit Trail (REVIEW & SHIP)
1. **Security & Diff Review:** Run `git diff origin/main...HEAD` and verify:
   - No secrets, tokens, or `.env` files staged.
   - No unintended changes to protected paths.
   - All external inputs validated at boundaries; owner/auth checks enforced.
2. **Commit Cleanly:** Stage and commit with a clear conventional commit message (`feat(...)`, `fix(...)`).
3. **Output PR Audit Trail:** Include all 4 sections in the PR body (or final runner summary):
   - **Rationale & Goals**
   - **Decisions Made** (key architectural/interface trade-offs)
   - **Challenges & Resolutions** (test/lint issues hit and fixed)
   - **Verification Checklist** (exact commands run and pass status)
