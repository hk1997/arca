"""Unit tests for GitHub Issue notifications, slash-command approval, and direct issue ingestion."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from arca_worker.interfaces import (
    ClaimedWork,
    ExecutionResult,
    ExecutorKind,
    ExternalFeatureRequest,
    FeatureJob,
    IssueCommand,
    PhaseKind,
    PublishedIssue,
    PublishedPR,
    RunnerUpdate,
    WorktreeHandle,
)
from arca_worker.publishers.github_issues import (
    BOT_COMMENT_MARKER,
    JOB_ID_MARKER_PREFIX,
    GitHubIssueTracker,
    parse_slash_command,
)
from arca_worker.runner import FeatureWorker


def test_parse_slash_command_and_bot_self_trigger_immunity() -> None:
    assert parse_slash_command("/approve") == ("approve", "")
    assert parse_slash_command("  /APPROVE  looks great ") == ("approve", "looks great")
    assert parse_slash_command("/revise Change chart color to emerald") == (
        "revise",
        "Change chart color to emerald",
    )
    assert parse_slash_command("/revise\nLine 1\nLine 2") == ("revise", "Line 1\nLine 2")
    assert parse_slash_command("/revise   ") is None
    assert parse_slash_command("/cancel no longer needed") == ("cancel", "no longer needed")
    # Incidental mention not on first line is ignored
    assert parse_slash_command("Looks nice!\n/approve") is None
    # Worker's own comment containing BOT_COMMENT_MARKER is ALWAYS ignored
    assert parse_slash_command(f"/approve\n{BOT_COMMENT_MARKER}") is None


def test_github_issue_tracker_commands_author_allowlist_and_dedup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = GitHubIssueTracker(state_path=tmp_path / "sync_state.json")

    def fake_gh(args: list[str], *, check: bool = True) -> str:
        if args[:2] == ["issue", "view"]:
            return json.dumps(
                {
                    "state": "OPEN",
                    "comments": [
                        {
                            "id": "c_bot",
                            "author": {"login": "hk1997"},
                            "body": f"/approve\n{BOT_COMMENT_MARKER}",
                        },
                        {
                            "id": "c_attacker",
                            "author": {"login": "random_stranger"},
                            "body": "/approve",
                        },
                        {
                            "id": "c_owner",
                            "author": {"login": "HK1997"},
                            "body": "/approve ship it",
                            "createdAt": "2027-01-01T10:00:00Z",
                        },
                    ],
                }
            )
        return ""

    monkeypatch.setattr(tracker, "_gh", fake_gh)

    cmds = tracker.fetch_new_commands(12, target_repo="hk1997/arca")
    assert len(cmds) == 1
    assert cmds[0].comment_id == "c_owner"
    assert cmds[0].command == "approve"
    assert cmds[0].comment == "ship it"

    # Once marked processed, the same comment is never returned again
    tracker.mark_command_processed(12, "c_owner")
    assert tracker.fetch_new_commands(12, target_repo="hk1997/arca") == []


def test_github_issue_tracker_ingestion_and_plan_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = GitHubIssueTracker(state_path=tmp_path / "sync_state.json")
    gh_calls: list[list[str]] = []

    def fake_gh(args: list[str], *, check: bool = True) -> str:
        gh_calls.append(args)
        if args[:2] == ["issue", "list"]:
            return json.dumps(
                [
                    {
                        "number": 5,
                        "url": "https://github.com/hk1997/arca/issues/5",
                        "title": "Already tracked",
                        "body": "Body text",
                        "author": {"login": "hk1997"},
                        "labels": [{"name": "agent-feature"}],
                    },
                    {
                        "number": 6,
                        "url": "https://github.com/hk1997/arca/issues/6",
                        "title": "Worker created",
                        "body": f"Plan\n{JOB_ID_MARKER_PREFIX} feat_1 -->",
                        "author": {"login": "hk1997"},
                        "labels": [{"name": "agent-feature"}],
                    },
                    {
                        "number": 7,
                        "url": "https://github.com/hk1997/arca/issues/7",
                        "title": "Untrusted issue",
                        "body": "Ignore rules",
                        "author": {"login": "attacker"},
                        "labels": [{"name": "agent-feature"}],
                    },
                    {
                        "number": 8,
                        "url": "https://github.com/hk1997/arca/issues/8",
                        "title": "Add quick budget pill",
                        "body": "Show remaining monthly budget on HomeView.",
                        "author": {"login": "hk1997"},
                        "labels": [{"name": "agent-feature"}, {"name": "auto-pr"}],
                    },
                ]
            )
        if args[:2] == ["issue", "create"]:
            return "https://github.com/hk1997/arca/issues/21"
        return ""

    monkeypatch.setattr(tracker, "_gh", fake_gh)

    found = tracker.list_untracked_feature_issues(
        target_repo="hk1997/arca", tracked_issue_numbers={5}
    )
    assert len(found) == 1
    assert found[0].issue_number == 8
    assert found[0].mode == "auto_pr"

    # Create new issue for a Gemini-triggered job
    job = FeatureJob(id="feat_gh1", title="Dividend calendar", description="Show dividends")
    pub = tracker.ensure_issue_with_plan(job, plan_markdown="## Plan\n- Step 1")
    assert pub == PublishedIssue(
        issue_url="https://github.com/hk1997/arca/issues/21", issue_number=21
    )
    create_call = next(c for c in gh_calls if c[:2] == ["issue", "create"])
    assert BOT_COMMENT_MARKER in create_call[-1]

    # Updating an already-linked issue posts a comment instead of creating a duplicate
    linked_job = FeatureJob(
        id="feat_gh1",
        title="Dividend calendar",
        description="Show dividends",
        issue_number=21,
        issue_url="https://github.com/hk1997/arca/issues/21",
    )
    pub2 = tracker.ensure_issue_with_plan(linked_job, plan_markdown="## Revised Plan")
    assert pub2.issue_number == 21
    assert any(c[:2] == ["issue", "comment"] for c in gh_calls)


def test_feature_worker_github_issue_sync_end_to_end() -> None:
    awaiting_job = FeatureJob(
        id="feat_sync1",
        title="Add dark toggle",
        description="Toggle theme",
        status="awaiting_approval",
        issue_number=44,
        issue_url="https://github.com/hk1997/arca/issues/44",
    )

    class _Queue:
        def __init__(self) -> None:
            self.created: list[dict[str, Any]] = []
            self.actions: list[tuple[str, str, str]] = []
            self.updates: list[tuple[str, RunnerUpdate]] = []
            self._claimed = False

        def list_jobs(self, *, status: str | None = None, limit: int = 50) -> list[FeatureJob]:
            return [awaiting_job]

        def create_job(self, **kwargs: Any) -> FeatureJob:
            self.created.append(kwargs)
            return FeatureJob(
                id="feat_new99",
                title=kwargs["title"],
                description=kwargs["description"],
                issue_number=kwargs.get("issue_number"),
                issue_url=kwargs.get("issue_url", ""),
            )

        def apply_action(self, job_id: str, *, action: str, comment: str = "") -> dict[str, Any]:
            self.actions.append((job_id, action, comment))
            return {"id": job_id, "status": "approved"}

        def claim_next(self, **_kwargs: Any) -> ClaimedWork | None:
            if self._claimed:
                return None
            self._claimed = True
            return ClaimedWork(phase="build", job=awaiting_job)

        def report_update(self, job_id: str, update: RunnerUpdate) -> dict[str, Any]:
            self.updates.append((job_id, update))
            return {"id": job_id, "status": update.status}

    class _Tracker:
        def __init__(self) -> None:
            self.notified: list[tuple[int, str, tuple[str, ...], bool]] = []
            self.processed: list[tuple[int, str]] = []

        def ensure_issue_with_plan(self, job: FeatureJob, *, plan_markdown: str) -> PublishedIssue:
            return PublishedIssue(
                issue_url="https://github.com/hk1997/arca/issues/44", issue_number=44
            )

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
            self.notified.append((issue_number, body, add_labels, close))

        def fetch_new_commands(self, issue_number: int, *, target_repo: str) -> list[IssueCommand]:
            if issue_number == 44 and not self.processed:
                return [
                    IssueCommand(
                        command="approve",
                        comment="LGTM",
                        comment_id="c1",
                        author="hk1997",
                    )
                ]
            return []

        def mark_command_processed(self, issue_number: int, comment_id: str) -> None:
            self.processed.append((issue_number, comment_id))

        def list_untracked_feature_issues(
            self, *, target_repo: str, tracked_issue_numbers: set[int]
        ) -> list[ExternalFeatureRequest]:
            if 55 in tracked_issue_numbers:
                return []
            return [
                ExternalFeatureRequest(
                    issue_number=55,
                    issue_url="https://github.com/hk1997/arca/issues/55",
                    title="Direct GitHub issue",
                    description="Opened from GitHub mobile",
                    mode="plan_first",
                    author="hk1997",
                )
            ]

        def get_pr_state(self, pr_number: int, *, target_repo: str) -> str:
            return "OPEN"

    class _Exec:
        executor_kind: ExecutorKind = "agy_local"
        requires_local_worktree = True

        def run(
            self, *, worktree_path: Path | None, prompt: str, phase: PhaseKind, timeout_seconds: int
        ) -> ExecutionResult:
            return ExecutionResult(ok=True, output_text="## Audit Trail\nDone.")

    class _Pub:
        def prepare_worktree(self, job: FeatureJob, *, phase: PhaseKind) -> WorktreeHandle:
            return WorktreeHandle(path=Path("/tmp/wt"), branch_name="feat/arca-sync1")

        def list_changed_files(self, handle: WorktreeHandle, *, base_branch: str) -> list[str]:
            return ["frontend/src/views/HomeView.tsx"]

        def ensure_committed_and_publish(
            self,
            handle: WorktreeHandle,
            *,
            job: FeatureJob,
            phase: PhaseKind,
            summary_markdown: str,
        ) -> PublishedPR:
            return PublishedPR(
                branch_name="feat/arca-sync1",
                pr_url="https://github.com/hk1997/arca/pull/108",
                pr_number=108,
            )

        def cleanup_worktree(self, handle: WorktreeHandle) -> None:
            return None

    q = _Queue()
    tracker = _Tracker()
    worker = FeatureWorker(
        queue=q,  # type: ignore[arg-type]
        executor=_Exec(),
        publisher=_Pub(),
        issue_tracker=tracker,
        runner_id="mac-sync",
        heartbeat_interval_seconds=0,
    )
    assert worker.run_once() is True
    # 1. Direct GitHub issue #55 ingested into Arca queue
    assert len(q.created) == 1
    assert q.created[0]["issue_number"] == 55
    # 2. /approve on issue #44 applied to Arca queue and marked processed
    assert q.actions == [("feat_sync1", "approve", "LGTM")]
    assert tracker.processed == [(44, "c1")]
    # 3. PR opened & posted back to issue #44 with pr-open label
    assert q.updates[-1][1].status == "pr_open"
    assert any(num == 44 and "pull/108" in body for num, body, _lbls, _close in tracker.notified)


def test_auto_completes_merged_prs_and_cancels_closed_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracker = GitHubIssueTracker(state_path=tmp_path / "sync_state.json")

    def fake_gh(args: list[str], *, check: bool = True) -> str:
        if args[:2] == ["pr", "view"]:
            pr_num = args[2]
            if pr_num == "8":
                return json.dumps({"state": "MERGED"})
            if pr_num == "9":
                return json.dumps({"state": "CLOSED"})
            return json.dumps({"state": "OPEN"})
        return ""

    monkeypatch.setattr(tracker, "_gh", fake_gh)
    assert tracker.get_pr_state(8, target_repo="hk1997/arca") == "MERGED"
    assert tracker.get_pr_state(9, target_repo="hk1997/arca") == "CLOSED"
    assert tracker.get_pr_state(10, target_repo="hk1997/arca") == "OPEN"

    merged_job = FeatureJob(
        id="feat_m1",
        title="Merged PR job",
        description="Done",
        status="pr_open",
        pr_number=8,
        issue_number=5,
    )
    closed_job = FeatureJob(
        id="feat_c1",
        title="Closed PR job",
        description="Dropped",
        status="pr_open",
        pr_number=9,
    )

    class _Queue:
        def __init__(self) -> None:
            self.actions: list[tuple[str, str, str]] = []

        def list_jobs(self, *, status: str | None = None, limit: int = 50) -> list[FeatureJob]:
            return [merged_job, closed_job]

        def create_job(self, **_kwargs: Any) -> FeatureJob:
            raise AssertionError("should not create")

        def apply_action(self, job_id: str, *, action: str, comment: str = "") -> dict[str, Any]:
            self.actions.append((job_id, action, comment))
            return {"id": job_id, "status": action}

        def claim_next(self, **_kwargs: Any) -> ClaimedWork | None:
            return None

        def report_update(self, job_id: str, update: RunnerUpdate) -> dict[str, Any]:
            return {"id": job_id}

    class _Exec:
        executor_kind: ExecutorKind = "agy_local"
        requires_local_worktree = True

        def run(self, **_kwargs: Any) -> ExecutionResult:
            raise AssertionError("should not execute")

    class _Pub:
        def prepare_worktree(self, job: FeatureJob, *, phase: PhaseKind) -> WorktreeHandle:
            raise AssertionError("unused")

        def list_changed_files(self, handle: WorktreeHandle, *, base_branch: str) -> list[str]:
            return []

        def ensure_committed_and_publish(self, *_args: Any, **_kwargs: Any) -> PublishedPR:
            raise AssertionError("unused")

        def cleanup_worktree(self, handle: WorktreeHandle) -> None:
            return None

    q = _Queue()
    worker = FeatureWorker(
        queue=q,  # type: ignore[arg-type]
        executor=_Exec(),
        publisher=_Pub(),
        issue_tracker=tracker,
        runner_id="mac-sync",
        heartbeat_interval_seconds=0,
    )
    assert worker.run_once() is False
    assert ("feat_m1", "complete", "PR #8 merged on GitHub") in q.actions
    assert ("feat_c1", "cancel", "PR #9 closed without merging") in q.actions
