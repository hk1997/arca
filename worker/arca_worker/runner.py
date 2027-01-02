"""Runner-agnostic FeatureWorker orchestrating JobQueue, AgentExecutor, and VcsPublisher."""

from __future__ import annotations

import logging
import signal
import threading
import time
from typing import Any

from arca_worker.guardrails import (
    build_prompt,
    find_protected_paths,
    find_unsafe_symlinks,
)
from arca_worker.interfaces import (
    AgentExecutor,
    ClaimedWork,
    IssueTracker,
    JobQueue,
    RunnerStatus,
    RunnerUpdate,
    VcsPublisher,
    WorktreeHandle,
)
from arca_worker.publishers.github_issues import AWAITING_APPROVAL_LABEL, PR_OPEN_LABEL

logger = logging.getLogger(__name__)


class FeatureWorker:
    """Claims one job at a time, executes it in an isolated worktree, and enforces guardrails."""

    def __init__(
        self,
        *,
        queue: JobQueue,
        executor: AgentExecutor,
        publisher: VcsPublisher,
        runner_id: str,
        target_repo: str = "hk1997/arca",
        lease_seconds: int = 1800,
        timeout_seconds: int = 1200,
        heartbeat_interval_seconds: int | None = None,
        issue_tracker: IssueTracker | None = None,
    ) -> None:
        self._queue = queue
        self._executor = executor
        self._publisher = publisher
        self._issue_tracker = issue_tracker
        self._runner_id = runner_id
        self._target_repo = target_repo
        self._lease_seconds = max(lease_seconds, timeout_seconds + 300)
        self._timeout_seconds = timeout_seconds
        self._heartbeat_interval = (
            heartbeat_interval_seconds
            if heartbeat_interval_seconds is not None
            else max(60, self._lease_seconds // 3)
        )
        self._stop_event = threading.Event()

    def _safe_report(self, job_id: str, update: RunnerUpdate) -> None:
        try:
            self._queue.report_update(job_id, update)
        except Exception as exc:
            logger.error("Failed to report status '%s' for job %s: %s", update.status, job_id, exc)

    def _start_heartbeat(
        self,
        job_id: str,
        *,
        active_status: RunnerStatus,
    ) -> tuple[threading.Event, threading.Thread | None]:
        stop_hb = threading.Event()
        if self._heartbeat_interval <= 0:
            return stop_hb, None

        def _loop() -> None:
            while not stop_hb.wait(self._heartbeat_interval):
                try:
                    self._queue.report_update(
                        job_id,
                        RunnerUpdate(
                            runner_id=self._runner_id,
                            status=active_status,
                            summary="Heartbeat: execution still running",
                            extend_lease_seconds=self._lease_seconds,
                        ),
                    )
                except Exception as exc:
                    logger.warning("Heartbeat update failed for %s: %s", job_id, exc)
                    return

        thread = threading.Thread(target=_loop, name=f"hb-{job_id}", daemon=True)
        thread.start()
        return stop_hb, thread

    def _safe_notify_issue(
        self,
        issue_number: int | None,
        *,
        target_repo: str,
        body: str,
        add_labels: tuple[str, ...] = (),
        remove_labels: tuple[str, ...] = (),
        close: bool = False,
    ) -> None:
        if self._issue_tracker is None or not issue_number:
            return
        try:
            self._issue_tracker.notify_issue(
                issue_number,
                target_repo=target_repo,
                body=body,
                add_labels=add_labels,
                remove_labels=remove_labels,
                close=close,
            )
        except Exception as exc:
            logger.warning("Failed to notify GitHub issue #%s: %s", issue_number, exc)

    def _sync_github_issues(self) -> None:
        """Ingest new `agent-feature` GitHub issues and apply `/approve`/`/revise`/`/cancel`."""
        if self._issue_tracker is None:
            return
        try:
            jobs = self._queue.list_jobs(limit=50)
        except Exception as exc:
            logger.warning("Skipping GitHub issue sync (failed to list Arca jobs): %s", exc)
            return

        tracked_nums = {
            j.issue_number
            for j in jobs
            if j.issue_number is not None and j.target_repo == self._target_repo
        }

        # 1. Ingest new user-opened GitHub issues labeled `agent-feature`
        try:
            new_issues = self._issue_tracker.list_untracked_feature_issues(
                target_repo=self._target_repo,
                tracked_issue_numbers=tracked_nums,
            )
            for ext in new_issues:
                created = self._queue.create_job(
                    title=ext.title,
                    description=ext.description,
                    mode=ext.mode,
                    target_repo=self._target_repo,
                    issue_url=ext.issue_url,
                    issue_number=ext.issue_number,
                    source="github",
                )
                tracked_nums.add(ext.issue_number)
                logger.info(
                    "Ingested GitHub issue #%s as Arca DevJob %s (%s)",
                    ext.issue_number,
                    created.id,
                    ext.mode,
                )
                self._safe_notify_issue(
                    ext.issue_number,
                    target_repo=self._target_repo,
                    body=(
                        f"Queued in Arca as `{created.id}` (`mode={ext.mode}`). "
                        f"Your Mac worker will pick this up shortly."
                    ),
                )
        except Exception as exc:
            logger.warning("Failed to ingest untracked GitHub issues: %s", exc)

        # 2. Auto-complete/cancel pr_open jobs whose PR was merged or closed on GitHub
        resolved_job_ids: set[str] = set()
        for job in jobs:
            if job.status != "pr_open" or not job.pr_number or job.target_repo != self._target_repo:
                continue
            try:
                pr_state = self._issue_tracker.get_pr_state(
                    job.pr_number, target_repo=job.target_repo
                )
            except Exception as exc:
                logger.warning("Failed to check PR #%s state: %s", job.pr_number, exc)
                continue
            if pr_state == "MERGED":
                try:
                    self._queue.apply_action(
                        job.id,
                        action="complete",
                        comment=f"PR #{job.pr_number} merged on GitHub",
                    )
                    resolved_job_ids.add(job.id)
                    logger.info("Marked job %s completed (PR #%s merged)", job.id, job.pr_number)
                except Exception as exc:
                    logger.warning("Failed to auto-complete job %s: %s", job.id, exc)
            elif pr_state == "CLOSED":
                try:
                    self._queue.apply_action(
                        job.id,
                        action="cancel",
                        comment=f"PR #{job.pr_number} closed without merging",
                    )
                    resolved_job_ids.add(job.id)
                    logger.info("Marked job %s cancelled (PR #%s closed)", job.id, job.pr_number)
                except Exception as exc:
                    logger.warning("Failed to auto-cancel job %s: %s", job.id, exc)

        # 3. Poll slash commands on tracked issues waiting on human review
        for job in jobs:
            if job.id in resolved_job_ids:
                continue
            if not job.issue_number or job.target_repo != self._target_repo:
                continue
            if job.status not in {"awaiting_approval", "pr_open", "failed"}:
                continue
            try:
                cmds = self._issue_tracker.fetch_new_commands(
                    job.issue_number,
                    target_repo=job.target_repo,
                )
            except Exception as exc:
                logger.warning("Failed to fetch commands for issue #%s: %s", job.issue_number, exc)
                continue
            if not cmds:
                continue

            # Process newest command; mark all unseen commands processed to prevent replays
            latest = cmds[-1]
            for c in cmds:
                self._issue_tracker.mark_command_processed(job.issue_number, c.comment_id)

            try:
                if latest.command == "approve":
                    self._queue.apply_action(job.id, action="approve", comment=latest.comment)
                    self._safe_notify_issue(
                        job.issue_number,
                        target_repo=job.target_repo,
                        body=f"Approved `{job.id}` — starting implementation on Mac worker.",
                        remove_labels=(AWAITING_APPROVAL_LABEL,),
                    )
                elif latest.command == "revise":
                    self._queue.apply_action(
                        job.id, action="request_revision", comment=latest.comment
                    )
                    self._safe_notify_issue(
                        job.issue_number,
                        target_repo=job.target_repo,
                        body=f"Revision requested for `{job.id}` — updating now.",
                        remove_labels=(AWAITING_APPROVAL_LABEL,),
                    )
                elif latest.command == "cancel":
                    self._queue.apply_action(job.id, action="cancel", comment=latest.comment)
                    self._safe_notify_issue(
                        job.issue_number,
                        target_repo=job.target_repo,
                        body=f"Cancelled `{job.id}`.",
                        remove_labels=(AWAITING_APPROVAL_LABEL, PR_OPEN_LABEL),
                        close=True,
                    )
            except Exception as exc:
                logger.warning(
                    "Failed to apply GitHub command '/%s' on job %s: %s",
                    latest.command,
                    job.id,
                    exc,
                )
                self._safe_notify_issue(
                    job.issue_number,
                    target_repo=job.target_repo,
                    body=f"Could not apply `/{latest.command}` to `{job.id}`: {exc}",
                )

    def run_once(self) -> bool:
        """Sync GitHub issues/commands, then claim and execute at most one job."""
        self._sync_github_issues()
        claimed = self._queue.claim_next(
            runner_id=self._runner_id,
            executor_kind=self._executor.executor_kind,
            lease_seconds=self._lease_seconds,
            target_repo=self._target_repo,
        )
        if claimed is None:
            return False

        self._execute_claimed(claimed)
        return True

    def _execute_claimed(self, work: ClaimedWork) -> None:
        job = work.job
        handle: WorktreeHandle | None = None
        active_status: RunnerStatus = "planning" if work.phase == "plan" else "building"
        stop_hb = threading.Event()
        hb_thread: threading.Thread | None = None

        logger.info("Executing job %s (%s): %s", job.id, work.phase, job.title)
        try:
            if self._executor.requires_local_worktree:
                handle = self._publisher.prepare_worktree(job, phase=work.phase)

            prompt = build_prompt(work)
            stop_hb, hb_thread = self._start_heartbeat(job.id, active_status=active_status)
            result = self._executor.run(
                worktree_path=handle.path if handle is not None else None,
                prompt=prompt,
                phase=work.phase,
                timeout_seconds=self._timeout_seconds,
            )
            stop_hb.set()

            if not result.ok:
                err_msg = result.stderr or result.output_text or f"Exit code {result.exit_code}"
                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="failed",
                        summary=f"{work.phase} phase failed (exit {result.exit_code})",
                        error=err_msg[:3800],
                    ),
                )
                self._safe_notify_issue(
                    job.issue_number,
                    target_repo=job.target_repo,
                    body=(
                        f"Execution failed during `{work.phase}` (exit {result.exit_code}):\n\n"
                        f"```\n{err_msg[:1000]}\n```\n\n"
                        "Reply `/revise <instructions>`, `/approve` to retry, or `/cancel`."
                    ),
                )
                return

            if work.phase == "plan":
                plan_md = result.output_text.strip()
                if not plan_md:
                    self._queue.report_update(
                        job.id,
                        RunnerUpdate(
                            runner_id=self._runner_id,
                            status="failed",
                            summary="Planner returned empty output",
                            error="Agent returned empty plan markdown.",
                        ),
                    )
                    return

                issue_url: str | None = job.issue_url or None
                issue_number: int | None = job.issue_number
                if self._issue_tracker is not None:
                    try:
                        published_issue = self._issue_tracker.ensure_issue_with_plan(
                            job, plan_markdown=plan_md
                        )
                        issue_url = published_issue.issue_url
                        issue_number = published_issue.issue_number
                    except Exception as exc:
                        logger.warning("Failed to publish plan to GitHub issue: %s", exc)

                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="awaiting_approval",
                        summary="Implementation plan ready for user approval",
                        plan_markdown=plan_md[:24000],
                        issue_url=issue_url,
                        issue_number=issue_number,
                    ),
                )
                return

            # Remote-managed executor returning its own published PR metadata
            if not self._executor.requires_local_worktree:
                if result.published_pr is None:
                    self._queue.report_update(
                        job.id,
                        RunnerUpdate(
                            runner_id=self._runner_id,
                            status="failed",
                            summary="Remote executor did not return PR metadata",
                            error=(
                                "Executor with requires_local_worktree=False completed without "
                                "returning published_pr metadata."
                            ),
                        ),
                    )
                    return
                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="pr_open",
                        summary=(
                            f"PR ready on {result.published_pr.branch_name}: "
                            f"{result.published_pr.pr_url}"
                        ),
                        branch_name=result.published_pr.branch_name,
                        pr_url=result.published_pr.pr_url,
                        pr_number=result.published_pr.pr_number,
                    ),
                )
                return

            assert handle is not None
            # Build / revise phase: enforce protected-path + symlink guardrails BEFORE push/PR
            changed_files = self._publisher.list_changed_files(
                handle, base_branch=job.base_branch
            )
            symlink_violations = find_unsafe_symlinks(handle.path, changed_files)
            if symlink_violations:
                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="failed",
                        summary="Blocked push: unsafe symlinks detected in worktree",
                        blocked_paths=symlink_violations,
                        error=f"Refused to push unsafe symlinks: {', '.join(symlink_violations)}",
                    ),
                )
                return

            blocked = find_protected_paths(changed_files)
            if blocked and not job.allow_protected_paths:
                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="failed",
                        summary="Blocked push: protected high-risk files modified",
                        blocked_paths=blocked,
                        error=(
                            "Refused to push branch because protected paths were modified "
                            f"without allow_protected_paths=true: {', '.join(blocked)}"
                        ),
                    ),
                )
                self._safe_notify_issue(
                    job.issue_number,
                    target_repo=job.target_repo,
                    body=(
                        "Blocked push because protected files were modified without explicit "
                        f"authorization: `{', '.join(blocked)}`."
                    ),
                )
                return

            published = self._publisher.ensure_committed_and_publish(
                handle,
                job=job,
                phase=work.phase,
                summary_markdown=result.output_text,
            )
            self._queue.report_update(
                job.id,
                RunnerUpdate(
                    runner_id=self._runner_id,
                    status="pr_open",
                    summary=f"PR ready on {published.branch_name}: {published.pr_url}",
                    branch_name=published.branch_name,
                    pr_url=published.pr_url,
                    pr_number=published.pr_number,
                    artifacts={"changed_files": changed_files},
                ),
            )
            self._safe_notify_issue(
                job.issue_number,
                target_repo=job.target_repo,
                body=(
                    f"PR is open and ready for review: {published.pr_url}\n\n"
                    f"Branch: `{published.branch_name}`\n"
                    "Reply `/revise <feedback>` to iterate on the PR, or merge directly on GitHub."
                ),
                add_labels=(PR_OPEN_LABEL,),
                remove_labels=(AWAITING_APPROVAL_LABEL,),
            )
        except Exception as exc:
            logger.exception("Unhandled error while processing job %s", job.id)
            self._safe_report(
                job.id,
                RunnerUpdate(
                    runner_id=self._runner_id,
                    status="failed",
                    summary=f"Worker exception during {work.phase}",
                    error=str(exc)[:3800],
                ),
            )
        finally:
            stop_hb.set()
            if hb_thread is not None:
                hb_thread.join(timeout=2.0)
            if handle is not None:
                self._publisher.cleanup_worktree(handle)

    def request_stop(self) -> None:
        self._stop_event.set()

    def serve_forever(self, *, poll_seconds: int = 60) -> None:
        """Continuously poll the queue until SIGINT/SIGTERM."""
        interval = max(10, int(poll_seconds))
        self._stop_event.clear()

        def _handle_signal(signum: int, _frame: Any) -> None:
            logger.info("Received signal %s; stopping after current cycle.", signum)
            self._stop_event.set()

        prev_sigterm = None
        if threading.current_thread() is threading.main_thread():
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

        logger.info(
            "Arca FeatureWorker (%s, executor=%s) polling every %ss",
            self._runner_id,
            self._executor.executor_kind,
            interval,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    worked = self.run_once()
                    if worked:
                        continue
                except KeyboardInterrupt:
                    logger.info("Worker interrupted; shutting down cleanly.")
                    return
                except Exception as exc:
                    logger.warning("Poll cycle error (will retry in %ss): %s", interval, exc)
                if self._stop_event.wait(interval):
                    return
        finally:
            if prev_sigterm is not None and threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGTERM, prev_sigterm)
            time.sleep(0)
