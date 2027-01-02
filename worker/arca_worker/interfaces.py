"""Core runner-agnostic interfaces and typed data contracts for Arca Feature Worker.

Swap any component independently without touching Arca's backend or MCP tools:
- `JobQueue`: ArcaApiQueue (v1) -> GitHubIssueQueue (future)
- `AgentExecutor`: AgyCliExecutor (local/remote) -> GeminiCliExecutor (GH Actions)
- `VcsPublisher`: GitHubCliPublisher (`git worktree` + `gh`) -> GitHubApiPublisher
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

PhaseKind = Literal["plan", "build", "revise"]
ExecutorKind = Literal["agy_local", "agy_remote", "github_actions", "custom"]
RunnerStatus = Literal["planning", "awaiting_approval", "building", "pr_open", "failed"]


@dataclass(frozen=True)
class FeatureJob:
    id: str
    title: str
    description: str
    rationale: str = ""
    acceptance_criteria: list[str] = field(default_factory=list)
    scope: list[str] = field(default_factory=lambda: ["backend", "frontend"])
    mode: Literal["plan_first", "auto_pr"] = "plan_first"
    priority: Literal["low", "medium", "high"] = "medium"
    target_repo: str = "hk1997/arca"
    base_branch: str = "main"
    allow_protected_paths: bool = False
    status: str = "queued"
    plan_markdown: str = ""
    branch_name: str = ""
    pr_url: str = ""
    pr_number: int | None = None
    issue_url: str = ""
    issue_number: int | None = None
    revision_notes: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FeatureJob:
        return cls(
            id=str(data["id"]),
            title=str(data.get("title") or ""),
            description=str(data.get("description") or ""),
            rationale=str(data.get("rationale") or ""),
            acceptance_criteria=[str(x) for x in (data.get("acceptance_criteria") or [])],
            scope=[str(x) for x in (data.get("scope") or ["backend", "frontend"])],
            mode="auto_pr" if data.get("mode") == "auto_pr" else "plan_first",
            priority=str(data.get("priority") or "medium"),  # type: ignore[arg-type]
            target_repo=str(data.get("target_repo") or "hk1997/arca"),
            base_branch=str(data.get("base_branch") or "main"),
            allow_protected_paths=bool(data.get("allow_protected_paths", False)),
            status=str(data.get("status") or "queued"),
            plan_markdown=str(data.get("plan_markdown") or ""),
            branch_name=str(data.get("branch_name") or ""),
            pr_url=str(data.get("pr_url") or ""),
            pr_number=int(data["pr_number"]) if data.get("pr_number") else None,
            issue_url=str(data.get("issue_url") or ""),
            issue_number=int(data["issue_number"]) if data.get("issue_number") else None,
            revision_notes=list(data.get("revision_notes") or []),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass(frozen=True)
class ClaimedWork:
    phase: PhaseKind
    job: FeatureJob


@dataclass(frozen=True)
class PublishedPR:
    branch_name: str
    pr_url: str
    pr_number: int | None = None


@dataclass(frozen=True)
class PublishedIssue:
    issue_url: str
    issue_number: int


@dataclass(frozen=True)
class IssueCommand:
    command: Literal["approve", "revise", "cancel"]
    comment: str
    comment_id: str
    author: str
    created_at: str = ""


@dataclass(frozen=True)
class ExternalFeatureRequest:
    issue_number: int
    issue_url: str
    title: str
    description: str
    mode: Literal["plan_first", "auto_pr"] = "plan_first"
    author: str = ""


@dataclass(frozen=True)
class ExecutionResult:
    ok: bool
    output_text: str
    stderr: str = ""
    exit_code: int = 0
    raw_metadata: dict[str, Any] = field(default_factory=dict)
    published_pr: PublishedPR | None = None


@dataclass(frozen=True)
class RunnerUpdate:
    runner_id: str
    status: RunnerStatus
    summary: str = ""
    plan_markdown: str | None = None
    branch_name: str | None = None
    pr_url: str | None = None
    pr_number: int | None = None
    issue_url: str | None = None
    issue_number: int | None = None
    blocked_paths: list[str] | None = None
    error: str | None = None
    extend_lease_seconds: int | None = None
    artifacts: dict[str, Any] | None = None

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "runner_id": self.runner_id,
            "status": self.status,
            "summary": self.summary,
        }
        for key in (
            "plan_markdown",
            "branch_name",
            "pr_url",
            "pr_number",
            "issue_url",
            "issue_number",
            "blocked_paths",
            "error",
            "extend_lease_seconds",
            "artifacts",
        ):
            val = getattr(self, key)
            if val is not None:
                payload[key] = val
        return payload


@dataclass(frozen=True)
class WorktreeHandle:
    path: Path
    branch_name: str


class JobQueue(Protocol):
    """Queue backend contract (Arca API today, GitHub Issues or SQS tomorrow)."""

    def claim_next(
        self,
        *,
        runner_id: str,
        executor_kind: ExecutorKind,
        lease_seconds: int,
        target_repo: str,
    ) -> ClaimedWork | None: ...

    def report_update(self, job_id: str, update: RunnerUpdate) -> dict[str, Any]: ...

    def list_jobs(
        self, *, status: str | None = None, limit: int = 50
    ) -> list[FeatureJob]: ...

    def create_job(
        self,
        *,
        title: str,
        description: str,
        mode: Literal["plan_first", "auto_pr"] = "plan_first",
        target_repo: str = "hk1997/arca",
        issue_url: str = "",
        issue_number: int | None = None,
        source: Literal["gemini", "cli", "mcp", "web", "github"] = "github",
    ) -> FeatureJob: ...

    def apply_action(
        self,
        job_id: str,
        *,
        action: Literal["approve", "request_revision", "cancel", "requeue", "complete"],
        comment: str = "",
    ) -> dict[str, Any]: ...


class IssueTracker(Protocol):
    """Optional async issue/notification tracker (GitHub Issues today, Linear/Jira tomorrow)."""

    def ensure_issue_with_plan(
        self,
        job: FeatureJob,
        *,
        plan_markdown: str,
    ) -> PublishedIssue: ...

    def notify_issue(
        self,
        issue_number: int,
        *,
        target_repo: str,
        body: str,
        add_labels: tuple[str, ...] = (),
        remove_labels: tuple[str, ...] = (),
        close: bool = False,
    ) -> None: ...

    def fetch_new_commands(
        self,
        issue_number: int,
        *,
        target_repo: str,
    ) -> list[IssueCommand]: ...

    def mark_command_processed(self, issue_number: int, comment_id: str) -> None: ...

    def list_untracked_feature_issues(
        self,
        *,
        target_repo: str,
        tracked_issue_numbers: set[int],
    ) -> list[ExternalFeatureRequest]: ...

    def get_pr_state(self, pr_number: int, *, target_repo: str) -> str: ...


class AgentExecutor(Protocol):
    """Coding agent execution contract (Mac `agy -p`, Remote Agent, or GH Actions CLI)."""

    @property
    def executor_kind(self) -> ExecutorKind: ...

    @property
    def requires_local_worktree(self) -> bool: ...

    def run(
        self,
        *,
        worktree_path: Path | None,
        prompt: str,
        phase: PhaseKind,
        timeout_seconds: int,
    ) -> ExecutionResult: ...


class VcsPublisher(Protocol):
    """Isolated git worktree & pull request publisher contract."""

    def prepare_worktree(self, job: FeatureJob, *, phase: PhaseKind) -> WorktreeHandle: ...

    def list_changed_files(self, handle: WorktreeHandle, *, base_branch: str) -> list[str]: ...

    def ensure_committed_and_publish(
        self,
        handle: WorktreeHandle,
        *,
        job: FeatureJob,
        phase: PhaseKind,
        summary_markdown: str,
    ) -> PublishedPR: ...

    def cleanup_worktree(self, handle: WorktreeHandle) -> None: ...
