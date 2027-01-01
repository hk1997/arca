# Arca Feature Worker (`arca-worker`)

Pluggable autonomous feature execution engine for **Arca**. Runs on your Mac at **$0 extra cost** using your existing Antigravity CLI (`agy -p`) login and `gh` CLI, with clean Protocol interfaces so you can swap to Antigravity Remote Agents or GitHub Actions later without changing Arca's backend or MCP tools.

## Architecture & Swappable Interfaces

| Interface (`arca_worker/interfaces.py`) | Default (Mac v1) | Future Drop-In Extensions |
| :--- | :--- | :--- |
| `JobQueue` | `ArcaApiQueue` (`/api/key/v1/dev/jobs/*`) | `GitHubIssueQueue`, SQS |
| `AgentExecutor` | `AgyCliExecutor` (`agy -p --sandbox`) | `--executor agy_remote` (`agy --remote-agent`), `GeminiCliExecutor` (GH Actions) |
| `VcsPublisher` | `GitHubCliPublisher` (isolated `git worktree` + `gh pr`) | GitHub REST/GraphQL API publisher |
| `IssueTracker` | `GitHubIssueTracker` (`gh issue` notifications + `/approve` / `/revise` / `/cancel`) | Linear, Jira, Slack |

## GitHub Issue Approval Workflow (Enabled by Default)

- Trigger from **Gemini App** (`request_arca_feature`) **or** open a GitHub Issue directly with the `agent-feature` label (add `auto-pr` label to skip plan approval).
- When planning finishes, the worker creates/updates a GitHub Issue with the full Markdown plan + `awaiting-approval` label so GitHub Mobile sends you an instant push notification.
- Reply on the issue with `/approve`, `/revise <feedback>`, or `/cancel` (strictly restricted to the repo owner / `--github-allowed-authors`).
- When the PR opens, it automatically includes `Closes #<issue_number>` and posts the PR link back onto the issue.

## Quickstart (Mac)

1. Ensure `agy` and `gh` are signed in on your Mac (`agy usage`, `gh auth status`).
2. Generate a Personal API Key in **Arca → Hub → MCP & API Keys**.
3. Install the macOS LaunchAgent template (or run one-shot manually):

```bash
cd worker
uv sync
uv run arca-worker install-launchd --write --repo-path /Users/hardikkhandelwal/Data/projects/arca
```

4. Add your `ARCA_API_KEY` to `~/.arca-worker/config.env` (`chmod 600`).
5. Test a single poll cycle (use `--executor dry_run` first to verify connectivity):

```bash
uv run arca-worker once --repo-path /Users/hardikkhandelwal/Data/projects/arca
```

6. Start the background Mac daemon:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.arca.feature-worker.plist
```

## Security Guardrails

- Runs every job inside an isolated `git worktree` under `~/.arca-worker/worktrees/<job_id>` — never touches your active repo checkout.
- Enforces `PROTECTED_PATHS` in Python **before** pushing or opening a PR (`oidc_stack.py`, `deploy.yml`, `deps.py`, `oauth.py`, `vault.py`).
- Never merges to `main`; every change opens a PR validated by `ci.yml` for human 1-tap merge.
