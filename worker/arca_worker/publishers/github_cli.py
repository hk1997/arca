"""Git worktree + GitHub CLI (`gh`) publisher for isolated branch and PR management."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from arca_worker.guardrails import (
    normalize_repo_relpath,
    scrub_subprocess_env,
    slugify_branch_part,
)
from arca_worker.interfaces import FeatureJob, PhaseKind, PublishedPR, WorktreeHandle

_PR_URL_RE = re.compile(r"https://github\.com/[^\s/]+/[^\s/]+/pull/(\d+)")
_SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def _validate_job_id(job_id: str) -> str:
    cleaned = job_id.strip()
    if not cleaned or not _SAFE_JOB_ID_RE.match(cleaned) or cleaned in {".", ".."}:
        raise ValueError(f"Unsafe job_id for worktree path: {job_id!r}")
    return cleaned


def _validate_ref(ref: str, *, label: str) -> str:
    cleaned = ref.strip()
    if (
        not cleaned
        or not _SAFE_BRANCH_RE.match(cleaned)
        or ".." in cleaned
        or "//" in cleaned
        or cleaned.endswith("/")
        or cleaned.endswith(".lock")
    ):
        raise ValueError(f"Unsafe git {label}: {ref!r}")
    return cleaned


class GitHubCliPublisher:
    """Creates isolated git worktrees and opens/updates Pull Requests via `gh`."""

    def __init__(
        self,
        *,
        repo_path: Path,
        worktrees_dir: Path | None = None,
        remote_name: str = "origin",
        keep_worktrees: bool = False,
    ) -> None:
        self._repo_path = repo_path.expanduser().resolve()
        self._worktrees_dir = (
            worktrees_dir.expanduser().resolve()
            if worktrees_dir is not None
            else Path.home() / ".arca-worker" / "worktrees"
        )
        self._remote = remote_name
        self._keep_worktrees = keep_worktrees

    def _git_raw(self, args: list[str], *, cwd: Path | None = None, check: bool = True) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd or self._repo_path),
            env=scrub_subprocess_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        if check and proc.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
            )
        return proc.stdout

    def _git(self, args: list[str], *, cwd: Path | None = None, check: bool = True) -> str:
        return self._git_raw(args, cwd=cwd, check=check).strip()

    def _gh(self, args: list[str], *, cwd: Path, check: bool = True) -> str:
        if not shutil.which("gh"):
            raise RuntimeError("GitHub CLI (`gh`) not found on PATH.")
        proc = subprocess.run(
            ["gh", *args],
            cwd=str(cwd),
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

    def _ensure_local_exclude(self, pattern: str) -> None:
        """Ensure pattern is in the repo's local .git/info/exclude (never committed)."""
        try:
            common_dir = self._git(["rev-parse", "--git-common-dir"])
            exclude_path = (self._repo_path / common_dir / "info" / "exclude").resolve()
            exclude_path.parent.mkdir(parents=True, exist_ok=True)
            existing = (
                exclude_path.read_text(encoding="utf-8").splitlines()
                if exclude_path.is_file()
                else []
            )
            if pattern not in existing:
                with exclude_path.open("a", encoding="utf-8") as fh:
                    if existing and existing[-1].strip():
                        fh.write("\n")
                    fh.write(f"{pattern}\n")
        except (OSError, RuntimeError):
            pass

    def _link_local_frontend_deps(self, worktree_path: Path) -> None:
        """Reuse local gitignored frontend/node_modules if present so `make lint/test` works."""
        src_modules = self._repo_path / "frontend" / "node_modules"
        dst_modules = worktree_path / "frontend" / "node_modules"
        if src_modules.is_dir() and dst_modules.parent.is_dir() and not dst_modules.exists():
            self._ensure_local_exclude("frontend/node_modules")
            try:
                os.symlink(src_modules, dst_modules)
            except OSError:
                pass

    def _unlink_helper_frontend_deps(self, worktree_path: Path) -> None:
        """Remove ONLY our own helper symlink to repo/frontend/node_modules (never agent links)."""
        src_modules = (self._repo_path / "frontend" / "node_modules").resolve()
        dst_modules = worktree_path / "frontend" / "node_modules"
        if not dst_modules.is_symlink():
            return
        try:
            if dst_modules.resolve(strict=False) == src_modules:
                dst_modules.unlink()
        except OSError:
            pass

    def prepare_worktree(self, job: FeatureJob, *, phase: PhaseKind) -> WorktreeHandle:
        safe_job_id = _validate_job_id(job.id)
        base_branch = _validate_ref(job.base_branch, label="base_branch")
        self._worktrees_dir.mkdir(parents=True, exist_ok=True)
        worktree_path = self._worktrees_dir / safe_job_id

        # Remove stale worktree directory if a previous crashed run left one behind
        if worktree_path.exists():
            self._git(["worktree", "remove", "--force", str(worktree_path)], check=False)
            if worktree_path.exists():
                shutil.rmtree(worktree_path, ignore_errors=True)
        self._git(["worktree", "prune"], check=False)

        self._git(["fetch", self._remote, "--", base_branch])

        branch_name = (
            _validate_ref(job.branch_name, label="branch_name")
            if job.branch_name.strip()
            else f"feat/arca-{safe_job_id}-{slugify_branch_part(job.title)}"
        )
        if phase == "plan":
            self._git(
                [
                    "worktree",
                    "add",
                    "--detach",
                    str(worktree_path),
                    f"{self._remote}/{base_branch}",
                ]
            )
            return WorktreeHandle(path=worktree_path, branch_name=branch_name)

        if phase == "revise":
            if not job.branch_name.strip():
                raise RuntimeError("Cannot run revise phase without an existing branch_name.")
            self._git(["fetch", self._remote, "--", branch_name])
            remote_ref = f"{self._remote}/{branch_name}"
            self._git(["rev-parse", "--verify", remote_ref])
            self._git(
                ["worktree", "add", "-B", branch_name, str(worktree_path), remote_ref]
            )
            self._link_local_frontend_deps(worktree_path)
            return WorktreeHandle(path=worktree_path, branch_name=branch_name)

        # Fresh feature branch off latest origin/<base_branch>
        self._git(
            [
                "worktree",
                "add",
                "-B",
                branch_name,
                str(worktree_path),
                f"{self._remote}/{base_branch}",
            ]
        )
        self._link_local_frontend_deps(worktree_path)
        return WorktreeHandle(path=worktree_path, branch_name=branch_name)

    def list_changed_files(self, handle: WorktreeHandle, *, base_branch: str) -> list[str]:
        """Fail-closed detection of all committed, staged, unstaged, renamed & untracked paths."""
        self._unlink_helper_frontend_deps(handle.path)
        safe_base = _validate_ref(base_branch, label="base_branch")
        raw_outputs = [
            # Committed diffs vs base branch (no-renames reports BOTH delete + add paths)
            self._git_raw(
                ["diff", "--name-only", "--no-renames", "-z", f"{self._remote}/{safe_base}...HEAD"],
                cwd=handle.path,
                check=True,
            ),
            # Unstaged working-tree modifications/deletions
            self._git_raw(
                ["diff", "--name-only", "--no-renames", "-z"],
                cwd=handle.path,
                check=True,
            ),
            # Staged index modifications/deletions/adds
            self._git_raw(
                ["diff", "--cached", "--name-only", "--no-renames", "-z"],
                cwd=handle.path,
                check=True,
            ),
            # Untracked files (individual files, never collapsed directories)
            self._git_raw(
                ["ls-files", "--others", "--exclude-standard", "-z"],
                cwd=handle.path,
                check=True,
            ),
        ]

        files: set[str] = set()
        for out in raw_outputs:
            for entry in out.split("\x00"):
                norm = normalize_repo_relpath(entry)
                if norm:
                    files.add(norm)
        return sorted(files)

    def _find_existing_pr(
        self, handle: WorktreeHandle, *, target_repo: str
    ) -> PublishedPR | None:
        raw = self._gh(
            [
                "pr",
                "view",
                handle.branch_name,
                "--repo",
                target_repo,
                "--json",
                "url,number",
            ],
            cwd=handle.path,
            check=False,
        )
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        url = str(parsed.get("url") or "").strip()
        num = parsed.get("number")
        if not url:
            return None
        return PublishedPR(
            branch_name=handle.branch_name,
            pr_url=url,
            pr_number=int(num) if num else None,
        )

    def ensure_committed_and_publish(
        self,
        handle: WorktreeHandle,
        *,
        job: FeatureJob,
        phase: PhaseKind,
        summary_markdown: str,
    ) -> PublishedPR:
        base_branch = _validate_ref(job.base_branch, label="base_branch")
        # Remove helper symlink before staging so it can never be committed
        self._unlink_helper_frontend_deps(handle.path)

        porcelain = self._git_raw(["status", "--porcelain"], cwd=handle.path, check=True)
        if porcelain.strip():
            self._git(["add", "-A"], cwd=handle.path)
            commit_msg = f"feat(arca): {job.title} ({job.id})"
            self._git(["commit", "-m", commit_msg], cwd=handle.path)

        compare_ref = (
            f"{self._remote}/{handle.branch_name}"
            if phase == "revise"
            else f"{self._remote}/{base_branch}"
        )
        ahead = self._git(
            ["rev-list", "--count", f"{compare_ref}..HEAD"],
            cwd=handle.path,
        )
        if int(ahead or "0") == 0:
            raise RuntimeError(
                f"Agent completed without producing any new commits ahead of {compare_ref}."
            )

        self._git(["push", "-u", self._remote, "--", handle.branch_name], cwd=handle.path)

        existing = self._find_existing_pr(handle, target_repo=job.target_repo)
        if phase == "revise" or existing is not None:
            pr_url = job.pr_url or (existing.pr_url if existing else "")
            pr_num = job.pr_number or (existing.pr_number if existing else None)
            if pr_url or pr_num:
                rev_text = (
                    summary_markdown.strip()
                    or "Applied requested revision and pushed updates."
                )
                comment_body = f"### Revision Update (`{job.id}`)\n\n{rev_text}"
                target = str(pr_num) if pr_num else pr_url
                self._gh(
                    [
                        "pr",
                        "comment",
                        target,
                        "--repo",
                        job.target_repo,
                        "--body",
                        comment_body,
                    ],
                    cwd=handle.path,
                )
                return PublishedPR(
                    branch_name=handle.branch_name,
                    pr_url=pr_url,
                    pr_number=pr_num,
                )

        closes_line = f"Closes #{job.issue_number}\n\n" if job.issue_number else ""
        pr_body = (
            f"{closes_line}"
            f"Automated Arca Feature Job `{job.id}` (triggered via Gemini / Arca MCP).\n\n"
            f"## Request\n"
            f"**Title:** {job.title}\n\n"
            f"{job.description}\n\n"
            f"---\n\n"
            f"{summary_markdown.strip() or 'Implemented feature on isolated branch.'}\n"
        )
        pr_out = self._gh(
            [
                "pr",
                "create",
                "--repo",
                job.target_repo,
                "--base",
                base_branch,
                "--head",
                handle.branch_name,
                "--title",
                f"feat: {job.title}",
                "--body",
                pr_body,
            ],
            cwd=handle.path,
        )
        match = _PR_URL_RE.search(pr_out)
        lines = [ln.strip() for ln in pr_out.splitlines() if ln.strip()]
        pr_url = match.group(0) if match else (lines[-1] if lines else "")
        pr_number = int(match.group(1)) if match else None
        if not pr_url:
            raise RuntimeError("gh pr create succeeded but did not output a PR URL.")
        return PublishedPR(
            branch_name=handle.branch_name,
            pr_url=pr_url,
            pr_number=pr_number,
        )

    def cleanup_worktree(self, handle: WorktreeHandle) -> None:
        if self._keep_worktrees:
            return
        self._git(["worktree", "remove", "--force", str(handle.path)], check=False)
        if handle.path.exists():
            shutil.rmtree(handle.path, ignore_errors=True)
        self._git(["worktree", "prune"], check=False)
