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


def _format_denied_actions(denied: Any) -> str:
    if not isinstance(denied, list) or not denied:
        return ""
    names = []
    for item in denied:
        if isinstance(item, dict):
            names.append(str(item.get("display_name") or item.get("action") or item))
        else:
            names.append(str(item))
    return ", ".join(names)


def _extract_text_from_obj(parsed: Any) -> tuple[str | None, dict[str, Any], bool, str, bool]:
    """Return (extracted_text, meta, is_err, error_detail, is_structured_envelope)."""
    if not isinstance(parsed, dict):
        return None, {}, False, "", False

    is_envelope = any(
        k in parsed
        for k in ("response", "result", "conversation_id", "status", "denied_actions", "error")
    )
    status_val = str(parsed.get("status") or "").strip().upper()
    err_str = str(parsed.get("error") or "").strip()
    denied_str = _format_denied_actions(parsed.get("denied_actions"))

    is_err = bool(
        parsed.get("is_error")
        or parsed.get("isError")
        or err_str
        or (status_val and status_val not in {"SUCCESS", "OK"})
    )

    extracted: str | None = None
    for key in ("result", "response", "text", "output", "content", "message"):
        val = parsed.get(key)
        if isinstance(val, str) and val.strip():
            extracted = val.strip()
            break
        if isinstance(val, list):
            parts = [
                str(block.get("text") or "")
                for block in val
                if isinstance(block, dict) and block.get("text")
            ]
            joined = "\n".join(p.strip() for p in parts if p.strip()).strip()
            if joined:
                extracted = joined
                break

    error_detail = err_str
    if denied_str and not extracted:
        is_err = True
        denied_msg = f"Antigravity CLI denied actions in headless mode: {denied_str}"
        error_detail = f"{error_detail}; {denied_msg}" if error_detail else denied_msg

    return extracted, parsed, is_err, error_detail, is_envelope


def _extract_agy_text(raw_stdout: str) -> tuple[str, dict[str, Any], bool, str]:
    """Parse `agy --output-format json` (single JSON or NDJSON), never dumping raw envelopes."""
    text = raw_stdout.strip()
    if not text:
        return "", {}, False, ""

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
            extracted, meta, is_err, err_detail, is_env = _extract_text_from_obj(obj)
            if extracted is not None or is_env:
                return extracted or "", meta, is_err, err_detail
        return text, {}, False, ""

    if isinstance(parsed, dict):
        extracted, meta, is_err, err_detail, is_env = _extract_text_from_obj(parsed)
        if extracted is not None or is_env:
            return extracted or "", meta, is_err, err_detail
        return json.dumps(parsed, indent=2), meta, is_err, err_detail

    if isinstance(parsed, list):
        for item in reversed(parsed):
            extracted, meta, is_err, err_detail, is_env = _extract_text_from_obj(item)
            if extracted is not None or is_env:
                return extracted or "", meta, is_err, err_detail
        return json.dumps(parsed, indent=2), {}, False, ""

    return text, {}, False, ""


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
        skip_permissions: bool = True,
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

        if self._skip_permissions:
            cmd.append("--dangerously-skip-permissions")
        elif phase == "plan":
            cmd.extend(["--mode", "plan"])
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

        output_text, raw_meta, is_err, err_detail = _extract_agy_text(proc.stdout or "")
        ok = proc.returncode == 0 and not is_err
        stderr_text = (proc.stderr or "").strip()
        if err_detail:
            stderr_text = f"{err_detail}\n{stderr_text}".strip() if stderr_text else err_detail
        elif is_err and not stderr_text:
            stderr_text = output_text or "Agent reported structured error"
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
