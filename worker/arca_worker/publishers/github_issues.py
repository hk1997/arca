"""GitHub Issues async notification, `/approve` command sync, and direct issue ingestion.

Uses the local authenticated `gh` CLI (zero GitHub PATs in AWS Lambda). Every worker-posted
issue body and comment includes `BOT_COMMENT_MARKER` so the worker can never self-trigger on
its own text even when authenticated under the repo owner's GitHub account.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from arca_worker.guardrails import scrub_subprocess_env
from arca_worker.interfaces import (
    ExternalFeatureRequest,
    FeatureJob,
    IssueCommand,
    PublishedIssue,
)

logger = logging.getLogger(__name__)

BOT_COMMENT_MARKER = "<!-- arca-worker-bot -->"
JOB_ID_MARKER_PREFIX = "<!-- arca-job-id:"
FEATURE_LABEL = "agent-feature"
AWAITING_APPROVAL_LABEL = "awaiting-approval"
PR_OPEN_LABEL = "pr-open"
AUTO_PR_LABEL = "auto-pr"

_ISSUE_URL_RE = re.compile(r"https://github\.com/[^\s/]+/[^\s/]+/issues/(\d+)")
_COMMAND_LINE_RE = re.compile(r"^/(approve|revise|cancel)(?:\s+(.*))?$", re.IGNORECASE)

_DEFAULT_LABELS: tuple[tuple[str, str, str], ...] = (
    (FEATURE_LABEL, "0E8A16", "Arca autonomous feature request"),
    (AWAITING_APPROVAL_LABEL, "FBCA04", "Implementation plan ready for /approve or /revise"),
    (PR_OPEN_LABEL, "1D76DB", "Autonomous PR opened and ready for review"),
    (AUTO_PR_LABEL, "5319E7", "Skip plan approval and open PR directly"),
)


def parse_slash_command(body: str) -> tuple[str, str] | None:
    """Parse a slash command on the first non-empty line, ignoring worker-authored comments."""
    if not body or BOT_COMMENT_MARKER in body:
        return None
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if not lines:
        return None
    match = _COMMAND_LINE_RE.match(lines[0])
    if not match:
        return None
    cmd = match.group(1).lower()
    inline_arg = (match.group(2) or "").strip()
    rest = "\n".join(lines[1:]).strip()
    comment = "\n".join(part for part in (inline_arg, rest) if part).strip()
    if cmd == "revise" and not comment:
        return None
    return cmd, comment


class GitHubIssueTracker:
    """Syncs Arca feature plans, PR updates, and `/approve` commands via GitHub Issues."""

    def __init__(
        self,
        *,
        allowed_authors: set[str] | None = None,
        state_path: Path | None = None,
        feature_label: str = FEATURE_LABEL,
    ) -> None:
        self._explicit_authors = (
            {a.strip().lower() for a in allowed_authors if a.strip()}
            if allowed_authors
            else None
        )
        self._state_path = (
            state_path.expanduser().resolve()
            if state_path is not None
            else Path.home() / ".arca-worker" / "github_sync_state.json"
        )
        self._feature_label = feature_label
        self._ensured_repos: set[str] = set()

    def _allowed_authors_for(self, target_repo: str) -> set[str]:
        if self._explicit_authors is not None:
            return self._explicit_authors
        owner = target_repo.split("/", 1)[0].strip().lower()
        return {owner} if owner else set()

    def _gh(self, args: list[str], *, check: bool = True) -> str:
        if not shutil.which("gh"):
            raise RuntimeError("GitHub CLI (`gh`) not found on PATH.")
        proc = subprocess.run(
            ["gh", *args],
            env=scrub_subprocess_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        if check and proc.returncode != 0:
            raise RuntimeError(
                f"gh {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
            )
        return proc.stdout.strip()

    def _load_state(self) -> dict[str, Any]:
        if not self._state_path.is_file():
            return {"processed_comments": {}}
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("processed_comments", {})
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"processed_comments": {}}

    def _save_state(self, state: dict[str, Any]) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        self._state_path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        try:
            os.chmod(self._state_path, 0o600)
        except OSError:
            pass

    def _ensure_labels(self, target_repo: str) -> None:
        if target_repo in self._ensured_repos:
            return
        for name, color, desc in _DEFAULT_LABELS:
            self._gh(
                [
                    "label",
                    "create",
                    name,
                    "--repo",
                    target_repo,
                    "--color",
                    color,
                    "--description",
                    desc,
                    "--force",
                ],
                check=False,
            )
        self._ensured_repos.add(target_repo)

    def ensure_issue_with_plan(
        self,
        job: FeatureJob,
        *,
        plan_markdown: str,
    ) -> PublishedIssue:
        self._ensure_labels(job.target_repo)
        controls = (
            "---\n"
            "**Next Steps (reply directly on this issue):**\n"
            "- `/approve` — start implementation and open a PR\n"
            "- `/revise <feedback>` — update this plan with your changes\n"
            "- `/cancel` — cancel this feature request\n\n"
            f"{BOT_COMMENT_MARKER}\n"
            f"{JOB_ID_MARKER_PREFIX} {job.id} -->"
        )

        if job.issue_number:
            comment_body = (
                f"## Updated Implementation Plan (`{job.id}`)\n\n"
                f"{plan_markdown.strip()}\n\n"
                f"{controls}"
            )
            self._gh(
                [
                    "issue",
                    "comment",
                    str(job.issue_number),
                    "--repo",
                    job.target_repo,
                    "--body",
                    comment_body,
                ]
            )
            self._gh(
                [
                    "issue",
                    "edit",
                    str(job.issue_number),
                    "--repo",
                    job.target_repo,
                    "--add-label",
                    AWAITING_APPROVAL_LABEL,
                ],
                check=False,
            )
            issue_url = job.issue_url or (
                f"https://github.com/{job.target_repo}/issues/{job.issue_number}"
            )
            return PublishedIssue(issue_url=issue_url, issue_number=job.issue_number)

        criteria_md = (
            "\n".join(f"- [ ] {c}" for c in job.acceptance_criteria)
            if job.acceptance_criteria
            else "_Derived in plan below_"
        )
        issue_body = (
            f"## Feature Request (`{job.id}`)\n"
            f"**Rationale:** {job.rationale or 'N/A'}\n"
            f"**Scope:** {', '.join(job.scope)}\n\n"
            f"{job.description}\n\n"
            f"### Acceptance Criteria\n{criteria_md}\n\n"
            f"---\n\n"
            f"## Proposed Implementation Plan\n\n"
            f"{plan_markdown.strip()}\n\n"
            f"{controls}"
        )
        out = self._gh(
            [
                "issue",
                "create",
                "--repo",
                job.target_repo,
                "--title",
                f"[Arca] {job.title}",
                "--label",
                self._feature_label,
                "--label",
                AWAITING_APPROVAL_LABEL,
                "--body",
                issue_body,
            ]
        )
        match = _ISSUE_URL_RE.search(out)
        if not match:
            raise RuntimeError(f"gh issue create did not return a GitHub issue URL: {out!r}")
        return PublishedIssue(issue_url=match.group(0), issue_number=int(match.group(1)))

    def notify_issue(
        self,
        issue_number: int,
        *,
        target_repo: str,
        body: str,
        add_labels: tuple[str, ...] = (),
        remove_labels: tuple[str, ...] = (),
        close: bool = False,
    ) -> None:
        self._ensure_labels(target_repo)
        tagged_body = f"{body.strip()}\n\n{BOT_COMMENT_MARKER}"
        self._gh(
            [
                "issue",
                "comment",
                str(issue_number),
                "--repo",
                target_repo,
                "--body",
                tagged_body,
            ]
        )
        edit_args = ["issue", "edit", str(issue_number), "--repo", target_repo]
        for lbl in add_labels:
            edit_args.extend(["--add-label", lbl])
        for lbl in remove_labels:
            edit_args.extend(["--remove-label", lbl])
        if len(edit_args) > 5:
            self._gh(edit_args, check=False)
        if close:
            self._gh(
                ["issue", "close", str(issue_number), "--repo", target_repo],
                check=False,
            )

    def fetch_new_commands(
        self,
        issue_number: int,
        *,
        target_repo: str,
    ) -> list[IssueCommand]:
        raw = self._gh(
            [
                "issue",
                "view",
                str(issue_number),
                "--repo",
                target_repo,
                "--json",
                "comments,state",
            ],
            check=False,
        )
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if str(data.get("state") or "").upper() != "OPEN":
            return []

        allowed = self._allowed_authors_for(target_repo)
        state = self._load_state()
        seen = set(state.get("processed_comments", {}).get(str(issue_number), []))

        commands: list[IssueCommand] = []
        for idx, c in enumerate(data.get("comments") or []):
            if not isinstance(c, dict):
                continue
            comment_id = str(c.get("id") or f"{c.get('createdAt', '')}#{idx}")
            if comment_id in seen:
                continue
            author = str((c.get("author") or {}).get("login") or "").strip().lower()
            if not author or author not in allowed:
                continue
            parsed = parse_slash_command(str(c.get("body") or ""))
            if parsed is None:
                continue
            cmd, text = parsed
            commands.append(
                IssueCommand(
                    command=cmd,  # type: ignore[arg-type]
                    comment=text,
                    comment_id=comment_id,
                    author=author,
                    created_at=str(c.get("createdAt") or ""),
                )
            )
        return commands

    def mark_command_processed(self, issue_number: int, comment_id: str) -> None:
        state = self._load_state()
        bucket: list[str] = list(state.get("processed_comments", {}).get(str(issue_number), []))
        if comment_id not in bucket:
            bucket.append(comment_id)
        state.setdefault("processed_comments", {})[str(issue_number)] = bucket[-100:]
        self._save_state(state)

    def list_untracked_feature_issues(
        self,
        *,
        target_repo: str,
        tracked_issue_numbers: set[int],
    ) -> list[ExternalFeatureRequest]:
        raw = self._gh(
            [
                "issue",
                "list",
                "--repo",
                target_repo,
                "--label",
                self._feature_label,
                "--state",
                "open",
                "--json",
                "number,url,title,body,author,labels",
                "--limit",
                "25",
            ],
            check=False,
        )
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(items, list):
            return []

        allowed = self._allowed_authors_for(target_repo)
        found: list[ExternalFeatureRequest] = []
        for row in items:
            if not isinstance(row, dict):
                continue
            num = int(row.get("number") or 0)
            if not num or num in tracked_issue_numbers:
                continue
            body = str(row.get("body") or "")
            if JOB_ID_MARKER_PREFIX in body or BOT_COMMENT_MARKER in body:
                continue
            author = str((row.get("author") or {}).get("login") or "").strip().lower()
            if not author or author not in allowed:
                continue
            labels = {
                str(lbl.get("name") or "").strip().lower()
                for lbl in (row.get("labels") or [])
                if isinstance(lbl, dict)
            }
            mode = "auto_pr" if AUTO_PR_LABEL in labels else "plan_first"
            title = str(row.get("title") or "").strip()
            if len(title) < 3:
                title = f"GitHub Issue #{num}"
            stripped_body = body.strip()
            desc = (
                stripped_body
                if len(stripped_body) >= 5
                else f"Implement GitHub issue #{num}: {title}"
            )
            found.append(
                ExternalFeatureRequest(
                    issue_number=num,
                    issue_url=str(row.get("url") or f"https://github.com/{target_repo}/issues/{num}"),
                    title=title[:180],
                    description=desc[:8000],
                    mode=mode,  # type: ignore[arg-type]
                    author=author,
                )
            )
        return found

    def get_pr_state(self, pr_number: int, *, target_repo: str) -> str:
        """Return uppercase GitHub PR state ('OPEN', 'MERGED', 'CLOSED') or '' on error."""
        raw = self._gh(
            [
                "pr",
                "view",
                str(pr_number),
                "--repo",
                target_repo,
                "--json",
                "state",
            ],
            check=False,
        )
        if not raw:
            return ""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return ""
        return str(data.get("state") or "").strip().upper()
