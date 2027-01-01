"""Antigravity CLI (`agy -p`) executor — supports local Mac and `--remote-agent` modes."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from arca_worker.guardrails import scrub_subprocess_env
from arca_worker.interfaces import ExecutionResult, ExecutorKind, PhaseKind


def _decode_maybe_bytes(val: str | bytes | None) -> str:
    if val is None:
        return ""
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    return str(val)


def _extract_text_from_obj(parsed: Any) -> tuple[str | None, dict[str, Any], bool]:
    if not isinstance(parsed, dict):
        return None, {}, False
    is_err = bool(parsed.get("is_error") or parsed.get("isError"))
    for key in ("result", "response", "text", "output", "content", "message"):
        val = parsed.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip(), parsed, is_err
        if isinstance(val, list):
            parts = [
                str(block.get("text") or "")
                for block in val
                if isinstance(block, dict) and block.get("text")
            ]
            joined = "\n".join(p.strip() for p in parts if p.strip()).strip()
            if joined:
                return joined, parsed, is_err
    return None, parsed, is_err


def _extract_agy_text(raw_stdout: str) -> tuple[str, dict[str, Any], bool]:
    """Parse `agy --output-format json` (single JSON or NDJSON), falling back to plain text."""
    text = raw_stdout.strip()
    if not text:
        return "", {}, False

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Handle NDJSON or prelude log lines before a final JSON object
        for line in reversed(text.splitlines()):
            stripped = line.strip()
            if not stripped.startswith("{"):
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            extracted, meta, is_err = _extract_text_from_obj(obj)
            if extracted is not None:
                return extracted, meta, is_err
        return text, {}, False

    if isinstance(parsed, dict):
        extracted, meta, is_err = _extract_text_from_obj(parsed)
        if extracted is not None:
            return extracted, meta, is_err
        return json.dumps(parsed, indent=2), meta, is_err

    if isinstance(parsed, list):
        for item in reversed(parsed):
            extracted, meta, is_err = _extract_text_from_obj(item)
            if extracted is not None:
                return extracted, meta, is_err
        return json.dumps(parsed, indent=2), {}, False

    return text, {}, False


class AgyCliExecutor:
    """Runs Antigravity CLI headlessly using the machine's cached Google AI plan login."""

    def __init__(
        self,
        *,
        agy_bin: str = "agy",
        model: str | None = None,
        effort: str | None = None,
        sandbox: bool = True,
        remote_agent: bool = False,
        remote_project: str | None = None,
        skip_permissions: bool = False,
    ) -> None:
        self._agy_bin = agy_bin
        self._model = model
        self._effort = effort
        self._sandbox = sandbox
        self._remote_agent = remote_agent
        self._remote_project = remote_project
        self._skip_permissions = skip_permissions

    @property
    def executor_kind(self) -> ExecutorKind:
        return "agy_remote" if self._remote_agent else "agy_local"

    @property
    def requires_local_worktree(self) -> bool:
        return not self._remote_agent

    def build_command(self, *, prompt: str, phase: PhaseKind, timeout_seconds: int) -> list[str]:
        resolved_bin = shutil.which(self._agy_bin) or self._agy_bin
        cmd: list[str] = [
            resolved_bin,
            "--print",
            prompt,
            "--output-format",
            "json",
            "--print-timeout",
            f"{max(60, int(timeout_seconds))}s",
        ]
        if self._remote_agent:
            cmd.append("--remote-agent")
            if self._remote_project:
                cmd.extend(["--project", self._remote_project])
        elif self._sandbox:
            cmd.append("--sandbox")

        if phase == "plan":
            cmd.extend(["--mode", "plan"])
        elif self._skip_permissions:
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.extend(["--mode", "auto"])

        if self._model:
            cmd.extend(["--model", self._model])
        if self._effort:
            cmd.extend(["--effort", self._effort])
        return cmd

    def run(
        self,
        *,
        worktree_path: Path | None,
        prompt: str,
        phase: PhaseKind,
        timeout_seconds: int,
    ) -> ExecutionResult:
        cmd = self.build_command(prompt=prompt, phase=phase, timeout_seconds=timeout_seconds)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(worktree_path) if worktree_path is not None else None,
                env=scrub_subprocess_env(),
                capture_output=True,
                text=True,
                timeout=timeout_seconds + 60,
                check=False,
            )
        except FileNotFoundError:
            return ExecutionResult(
                ok=False,
                output_text="",
                stderr=f"Antigravity CLI binary '{self._agy_bin}' not found on PATH.",
                exit_code=127,
            )
        except subprocess.TimeoutExpired as exc:
            return ExecutionResult(
                ok=False,
                output_text=_decode_maybe_bytes(exc.stdout),
                stderr=f"Execution timed out after {timeout_seconds}s.",
                exit_code=124,
            )

        output_text, raw_meta, is_err = _extract_agy_text(proc.stdout or "")
        ok = proc.returncode == 0 and not is_err
        stderr_text = (proc.stderr or "").strip()
        if is_err and not stderr_text:
            stderr_text = output_text or "Agent reported structured is_error=true"
        return ExecutionResult(
            ok=ok,
            output_text=output_text,
            stderr=stderr_text,
            exit_code=proc.returncode if proc.returncode != 0 else (1 if is_err else 0),
            raw_metadata=raw_meta,
        )


class DryRunExecutor:
    """No-op executor for smoke-testing the end-to-end queue without invoking an LLM."""

    @property
    def executor_kind(self) -> ExecutorKind:
        return "custom"

    @property
    def requires_local_worktree(self) -> bool:
        return True

    def run(
        self,
        *,
        worktree_path: Path | None,
        prompt: str,
        phase: PhaseKind,
        timeout_seconds: int,
    ) -> ExecutionResult:
        summary = (
            f"## Dry-Run Plan ({phase})\n\n"
            f"- Worktree: `{worktree_path}`\n"
            f"- Prompt length: {len(prompt)} chars\n"
            f"- Timeout budget: {timeout_seconds}s\n"
        )
        return ExecutionResult(ok=True, output_text=summary, exit_code=0)
