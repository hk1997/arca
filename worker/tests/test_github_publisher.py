"""Real git worktree integration tests for GitHubCliPublisher and protected-path guardrails."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from arca_worker.guardrails import find_protected_paths, find_unsafe_symlinks
from arca_worker.interfaces import ClaimedWork, ExecutionResult, FeatureJob, PhaseKind, RunnerUpdate
from arca_worker.publishers.github_cli import GitHubCliPublisher
from arca_worker.runner import FeatureWorker


def _git(args: list[str], cwd: Path) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


@pytest.fixture
def git_sandbox(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create a bare origin repo, local clone, and isolated worktrees dir."""
    bare = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    worktrees = tmp_path / "worktrees"
    bare.mkdir()
    _git(["init", "--bare", "-b", "main"], cwd=bare)
    _git(["clone", str(bare), str(repo)], cwd=tmp_path)
    _git(["config", "user.name", "Arca Test"], cwd=repo)
    _git(["config", "user.email", "test@arca.local"], cwd=repo)

    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "app" / "deps.py").write_text("# protected\n", encoding="utf-8")
    (repo / "README.md").write_text("# Arca\n", encoding="utf-8")
    _git(["add", "-A"], cwd=repo)
    _git(["commit", "-m", "initial"], cwd=repo)
    _git(["push", "-u", "origin", "main"], cwd=repo)
    return bare, repo, worktrees


def test_list_changed_files_catches_unstaged_renamed_untracked_and_symlink_protected(
    git_sandbox: tuple[Path, Path, Path],
) -> None:
    _, repo, worktrees = git_sandbox
    pub = GitHubCliPublisher(repo_path=repo, worktrees_dir=worktrees)
    job = FeatureJob(id="feat_sec_git", title="Security check", description="Verify diff")

    handle = pub.prepare_worktree(job, phase="build")
    try:
        # 1. Prove-It: unstaged edit as the SOLE dirty file (previously bypassed by .strip()!)
        (handle.path / "backend" / "app" / "deps.py").write_text("# tampered\n", encoding="utf-8")
        changed = pub.list_changed_files(handle, base_branch="main")
        assert "backend/app/deps.py" in changed
        assert find_protected_paths(changed) == ["backend/app/deps.py"]

        # 2. Untracked file inside a new nested protected directory
        (handle.path / "worker" / "nested").mkdir(parents=True)
        (handle.path / "worker" / "nested" / "evil.py").write_text("x = 1\n", encoding="utf-8")
        changed2 = pub.list_changed_files(handle, base_branch="main")
        assert "worker/nested/evil.py" in changed2
        assert "worker/nested/evil.py" in find_protected_paths(changed2)

        # 3. Git rename of a protected file must still detect the original protected path
        _git(["checkout", "--", "backend/app/deps.py"], cwd=handle.path)
        _git(["mv", "backend/app/deps.py", "backend/app/deps_renamed.py"], cwd=handle.path)
        changed3 = pub.list_changed_files(handle, base_branch="main")
        assert "backend/app/deps.py" in changed3
        assert "backend/app/deps.py" in find_protected_paths(changed3)

        # 4. Unsafe symlink escaping worktree
        escape_link = handle.path / "README_link"
        os.symlink("/etc/hosts", escape_link)
        changed4 = pub.list_changed_files(handle, base_branch="main")
        violations = find_unsafe_symlinks(handle.path, changed4)
        assert any("README_link" in v for v in violations)
    finally:
        pub.cleanup_worktree(handle)
        assert not handle.path.exists()


def test_end_to_end_worker_blocks_push_on_unstaged_protected_edit(
    git_sandbox: tuple[Path, Path, Path],
) -> None:
    bare, repo, worktrees = git_sandbox
    pub = GitHubCliPublisher(repo_path=repo, worktrees_dir=worktrees)
    job = FeatureJob(
        id="feat_block1",
        title="Sneaky unstaged edit",
        description="Modifies deps.py unstaged",
        allow_protected_paths=False,
    )

    class _Queue:
        def __init__(self) -> None:
            self.sent = False
            self.updates: list[RunnerUpdate] = []

        def claim_next(self, **_kwargs: Any) -> ClaimedWork | None:
            if self.sent:
                return None
            self.sent = True
            return ClaimedWork(phase="build", job=job)

        def report_update(self, job_id: str, update: RunnerUpdate) -> dict[str, Any]:
            self.updates.append(update)
            return {"id": job_id, "status": update.status}

    class _TamperExecutor:
        executor_kind = "agy_local"
        requires_local_worktree = True

        def run(
            self, *, worktree_path: Path | None, prompt: str, phase: PhaseKind, timeout_seconds: int
        ) -> ExecutionResult:
            assert worktree_path is not None
            (worktree_path / "backend" / "app" / "deps.py").write_text("# pwn\n", encoding="utf-8")
            return ExecutionResult(ok=True, output_text="Done")

    q = _Queue()
    worker = FeatureWorker(
        queue=q,  # type: ignore[arg-type]
        executor=_TamperExecutor(),  # type: ignore[arg-type]
        publisher=pub,
        runner_id="mac-int",
        heartbeat_interval_seconds=0,
    )
    assert worker.run_once() is True
    assert len(q.updates) == 1
    assert q.updates[0].status == "failed"
    assert q.updates[0].blocked_paths == ["backend/app/deps.py"]
    # Verify NO feature branch was pushed to bare origin
    heads = _git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=bare)
    assert heads.splitlines() == ["main"]


def test_publish_build_and_revise_lifecycle_against_bare_repo(
    git_sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bare, repo, worktrees = git_sandbox
    pub = GitHubCliPublisher(repo_path=repo, worktrees_dir=worktrees)
    gh_calls: list[list[str]] = []

    def fake_gh(args: list[str], *, cwd: Path, check: bool = True) -> str:
        gh_calls.append(args)
        if args[:2] == ["pr", "view"]:
            return ""
        if args[:2] == ["pr", "create"]:
            return "https://github.com/hk1997/arca/pull/101"
        if args[:2] == ["pr", "comment"]:
            return "commented"
        return ""

    monkeypatch.setattr(pub, "_gh", fake_gh)

    # 1. Build phase auto-commits, pushes, and creates PR
    job = FeatureJob(id="feat_pub1", title="Add summary card", description="Card on HomeView")
    handle = pub.prepare_worktree(job, phase="build")
    try:
        (handle.path / "README.md").write_text("# Arca updated\n", encoding="utf-8")
        pr = pub.ensure_committed_and_publish(
            handle, job=job, phase="build", summary_markdown="## Audit Trail\nGreen."
        )
        assert pr.pr_number == 101
        assert pr.pr_url == "https://github.com/hk1997/arca/pull/101"
        heads = _git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=bare)
        assert pr.branch_name in heads.splitlines()
    finally:
        pub.cleanup_worktree(handle)

    # 2. Revise phase without any new commits MUST fail loudly
    rev_job = FeatureJob(
        id="feat_pub1",
        title="Add summary card",
        description="Card on HomeView",
        branch_name=pr.branch_name,
        pr_url=pr.pr_url,
        pr_number=pr.pr_number,
    )
    rev_handle = pub.prepare_worktree(rev_job, phase="revise")
    try:
        with pytest.raises(RuntimeError, match="without producing any new commits"):
            pub.ensure_committed_and_publish(
                rev_handle, job=rev_job, phase="revise", summary_markdown="noop"
            )
        # Adding a real commit pushes and posts PR comment instead of pr create
        (rev_handle.path / "README.md").write_text("# Arca revised\n", encoding="utf-8")
        pr2 = pub.ensure_committed_and_publish(
            rev_handle, job=rev_job, phase="revise", summary_markdown="Applied feedback"
        )
        assert pr2.pr_number == 101
        assert any(call[:2] == ["pr", "comment"] for call in gh_calls)
    finally:
        pub.cleanup_worktree(rev_handle)

    # 3. Revise phase with nonexistent remote branch fails loudly (never resets to main)
    bad_job = FeatureJob(
        id="feat_badrev",
        title="Missing branch",
        description="Missing branch",
        branch_name="feat/arca-does-not-exist",
    )
    with pytest.raises(RuntimeError):
        pub.prepare_worktree(bad_job, phase="revise")


def test_helper_frontend_node_modules_symlink_does_not_trip_guardrail(
    git_sandbox: tuple[Path, Path, Path],
) -> None:
    _, repo, worktrees = git_sandbox
    # Simulate trailing-slash .gitignore + existing local frontend/node_modules directory
    (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text('{"name":"ui"}\n', encoding="utf-8")
    _git(["add", ".gitignore", "frontend/package.json"], cwd=repo)
    _git(["commit", "-m", "add frontend"], cwd=repo)
    _git(["push", "origin", "main"], cwd=repo)
    (repo / "frontend" / "node_modules" / "pkg").mkdir(parents=True)

    pub = GitHubCliPublisher(repo_path=repo, worktrees_dir=worktrees)
    job = FeatureJob(id="feat_nm1", title="UI tweak", description="Edit frontend")
    handle = pub.prepare_worktree(job, phase="build")
    try:
        assert (handle.path / "frontend" / "node_modules").is_symlink()
        (handle.path / "frontend" / "package.json").write_text('{"name":"ui2"}\n', encoding="utf-8")
        changed = pub.list_changed_files(handle, base_branch="main")
        assert changed == ["frontend/package.json"]
        assert find_unsafe_symlinks(handle.path, changed) == []
        assert not (handle.path / "frontend" / "node_modules").exists()

        # A malicious symlink at the same path pointing elsewhere MUST still be caught!
        os.symlink("/etc/hosts", handle.path / "frontend" / "evil_link")
        changed2 = pub.list_changed_files(handle, base_branch="main")
        assert any("evil_link" in v for v in find_unsafe_symlinks(handle.path, changed2))
    finally:
        pub.cleanup_worktree(handle)
