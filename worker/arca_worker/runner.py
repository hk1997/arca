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
    JobQueue,
    RunnerStatus,
    RunnerUpdate,
    VcsPublisher,
    WorktreeHandle,
)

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
    ) -> None:
        self._queue = queue
        self._executor = executor
        self._publisher = publisher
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

    def run_once(self) -> bool:
        """Claim and execute at most one job. Returns True if a job was processed."""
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
                self._queue.report_update(
                    job.id,
                    RunnerUpdate(
                        runner_id=self._runner_id,
                        status="awaiting_approval",
                        summary="Implementation plan ready for user approval",
                        plan_markdown=plan_md[:24000],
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
