# AGENTS.md — Arca Engineering & Agentic Guidelines

This file governs all AI coding agents (Antigravity `agy`, Gemini CLI, Claude Code, and CI runners) working on **Arca** (`hk1997/arca`).

## 1. Architecture Map

Arca is a serverless personal wealth, spend, investment, and Second Brain superapp:

- **Backend (`backend/`)**: Python 3.12 FastAPI + Mangum on AWS Lambda (`arca-prod-api`, 1024 MB, 30s timeout) with Amazon DynamoDB single-table storage (`pk`, `sk`, `gsi1pk`, `gsi1sk`, `ttl`).
  - Entrypoint: `backend/app/main.py`
  - Schemas: `backend/app/models.py`
  - DB helpers: `backend/app/db.py` (`put_item`, `get_item`, `delete_item`, `query_prefix`, `query_gsi1`, Decimal conversion)
  - Auth context: `backend/app/deps.py` (`AuthContext`, Cognito JWT + Personal API Key `/api/key/v1/*`)
  - Domain modules: `backend/app/modules/*.py` (`auth`, `wealth`, `expenses`, `portfolio`, `goals`, `automations`, `brain`, `vault`, `whatsapp`, `trackers`, `dev_jobs`, `oauth`, `mcp_remote`)
  - Tests: `backend/tests/` (`pytest` + `moto` DynamoDB, zero live network calls)
- **Local MCP Server (`mcp/`)**: Stdio FastMCP server (`mcp/arca_mcp/server.py`) calling `/api/key/v1/*` with `ARCA_API_KEY`.
- **Frontend (`frontend/`)**: React + TypeScript + Vite mobile-first PWA deployed to S3 + CloudFront.
- **Infrastructure (`infra/`)**: AWS CDK (Python) — `infra/stacks/arca_stack.py` and `infra/stacks/oidc_stack.py`.
- **Feature Worker (`worker/`)**: Pluggable runner package (`arca_worker`) that polls Arca's DevJob queue and executes features locally (Mac `agy -p`) or via swappable remote/CI executors.

## 2. Mandatory Coding & Interface Rules

1. **MCP Parity Rule:** Whenever you add or change an MCP tool, update **both**:
   - `backend/app/modules/mcp_remote.py` (Remote Streamable HTTP `/mcp` for Gemini App — strict Gemini JSON Schema, no unsupported keywords, accurate `annotations`), AND
   - `mcp/arca_mcp/server.py` (Local stdio MCP for CLI).
   Update tool count & contract assertions in `backend/tests/test_remote_mcp_oauth.py`.
2. **DynamoDB Single-Table Keys:** Namespace all household items under `pk = f"HH#{ctx.household_id}"` with explicit `sk` prefixes (`ACC#`, `EXP#`, `PORT#`, `GOAL#`, `BRAIN#`, `DEVJOB#`, etc.). Never scan the table.
3. **Contract First & Backward Compatibility:** Validate all external inputs with Pydantic v2 models in `backend/app/models.py`. Prefer additive optional fields over breaking changes.
4. **Zero Live Network in Unit Tests:** Mock all external HTTP calls (`yfinance`, Meta Graph API, GitHub, etc.) in `pytest` and `vitest`.
5. **Keep Lambda Lean:** Do not add heavy local-only dev/worker dependencies to `backend/pyproject.toml`.

## 3. Security Invariants & Protected Paths

Arca manages real household finances and an E2EE Password Vault. Follow these boundaries strictly:

- **Never commit secrets**, tokens, `.env` files, or API keys.
- **Browser-only integration secrets:** Integration credentials (e.g., WhatsApp) must block API keys via `_require_browser_session` and mask secrets in responses.
- **Write-only Password Vault:** MCP tools may never read back plaintext passwords.
- **Owner-scoped Dev Jobs:** Feature jobs (`dev_jobs.py`) require household owner authorization (`created_by`) and must never be triggered from untrusted webhooks (e.g., WhatsApp forwards).
- **Protected High-Risk Paths:** Do **not** modify any of the following files or directories during unattended agent runs unless the job explicitly sets `allow_protected_paths: true` (which is only allowed in `plan_first` mode with explicit user approval):
  - `infra/stacks/oidc_stack.py`, `infra/stacks/arca_stack.py`
  - `.github/workflows/` (`deploy.yml`, `ci.yml`, etc.)
  - `scripts/build_lambda.sh`
  - `backend/app/deps.py`, `backend/app/modules/oauth.py`, `backend/app/modules/vault.py`, `backend/app/modules/dev_jobs.py`
  - `worker/`, `.agents/`, `AGENTS.md`, `GEMINI.md`
- **Human-Gated Merge:** Never merge to `main` or push directly to `main`. Merging to `main` triggers automatic production AWS deployment via `deploy.yml`.

## 4. Lifecycle & Verification Gates

For every feature or bug fix, follow `.agents/skills/arca-feature-authoring/SKILL.md`:

1. **DEFINE & PLAN:** Restate rationale, list affected files, define verifiable acceptance criteria.
2. **BUILD (TDD):** Implement incrementally on a feature branch (`feat/...` or `fix/...`) with unit tests.
3. **VERIFY:** Run all relevant quality gates before committing:
   ```bash
   make lint
   make test
   make synth   # required whenever backend or infra changes
   ```
4. **REVIEW & AUDIT TRAIL:** Self-review diff for security, MCP parity, and edge cases; include Rationale, Decisions Made, Challenges & Resolutions, and Verification Checklist in the PR description.
