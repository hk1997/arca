"""Runner-agnostic Feature Development Job queue (`/api/v1/dev/jobs`).

Provides a versioned, DynamoDB-backed control plane that decouples feature triggers
(Gemini App `/mcp`, Gemini CLI, or Arca PWA) from execution runners (Mac `agy -p`,
Antigravity Remote Agents, or GitHub Actions).
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db import get_item, put_item, put_item_conditional, query_gsi1, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    DevJobActionRequest,
    DevJobClaimRequest,
    DevJobCreate,
    DevJobRunnerUpdate,
    utc_now_iso,
)

router = APIRouter(prefix="/api/v1/dev", tags=["dev_jobs"])

DEV_JOB_SCHEMA_VERSION = 1
MAX_AUDIT_ENTRIES = 50
MAX_REVISION_NOTES = 30
MAX_DICT_JSON_BYTES = 16384

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")

_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
_ACTIVE_LEASE_STATUSES = {"planning", "building"}
_CLAIMABLE_STATUSES = {"queued", "approved", "needs_revision"}
_GSI_INDEXED_STATUSES = _CLAIMABLE_STATUSES | _ACTIVE_LEASE_STATUSES
_WORKER_ONLINE_WINDOW_SECONDS = 180
_WORKER_HEARTBEAT_SK = "DEVWORKER#LAST_SEEN"

_RUNNER_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "planning": {"planning", "awaiting_approval", "failed"},
    "building": {"building", "pr_open", "failed"},
}


def _active_gsi_pk(household_id: str) -> str:
    return f"HH#{household_id}#DEVJOB_ACTIVE"


def _sync_active_gsi(item: dict[str, Any], household_id: str) -> None:
    """Keep GSI1 sparsely populated with only claimable/in-flight jobs for O(active) polling."""
    status = str(item.get("status") or "")
    if status in _GSI_INDEXED_STATUSES:
        rank = _PRIORITY_RANK.get(str(item.get("priority") or "medium"), 1)
        created = str(item.get("created_at") or utc_now_iso())
        item["gsi1pk"] = _active_gsi_pk(household_id)
        item["gsi1sk"] = f"{rank}#{created}#{item['id']}"
    else:
        item.pop("gsi1pk", None)
        item.pop("gsi1sk", None)


def _require_dev_owner(ctx: AuthContext) -> None:
    """Fail-closed authorization: only the household owner may manage dev jobs."""
    hh = get_item(f"HH#{ctx.household_id}", "META")
    created_by = str((hh or {}).get("created_by") or "").strip()
    if not created_by or created_by != ctx.user_id:
        raise HTTPException(
            status_code=403,
            detail="Only the household owner can manage Arca feature development jobs.",
        )


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        return None


def _is_lease_expired(job: dict[str, Any], now: datetime) -> bool:
    exp = _parse_iso(str(job.get("lease_expires_at") or ""))
    if exp is None:
        return True
    return exp <= now


def _append_audit(
    job: dict[str, Any],
    *,
    event: str,
    status: str,
    actor: str,
    summary: str = "",
) -> None:
    log = list(job.get("audit_log") or [])
    log.append(
        {
            "at": utc_now_iso(),
            "event": event,
            "status": status,
            "actor": actor,
            "summary": summary[:500],
        }
    )
    job["audit_log"] = log[-MAX_AUDIT_ENTRIES:]


def _sanitize_job(raw: dict[str, Any], *, include_plan: bool = True) -> dict[str, Any]:
    out = {k: v for k, v in raw.items() if k not in {"pk", "sk", "gsi1pk", "gsi1sk"}}
    if not include_plan and "plan_markdown" in out:
        plan = str(out.get("plan_markdown") or "")
        out["has_plan"] = bool(plan)
        out["plan_preview"] = plan[:280] + ("…" if len(plan) > 280 else "")
        out.pop("plan_markdown", None)
    else:
        out["has_plan"] = bool(out.get("plan_markdown"))
    return out


def _validate_branch_name(branch: str, *, field_name: str = "base_branch") -> str:
    cleaned = branch.strip()
    if (
        not cleaned
        or not _BRANCH_RE.match(cleaned)
        or ".." in cleaned
        or "//" in cleaned
        or cleaned.endswith("/")
        or cleaned.endswith(".lock")
    ):
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} name")
    return cleaned


def _validate_repo_and_branch(target_repo: str, base_branch: str) -> tuple[str, str]:
    repo = target_repo.strip()
    if not _REPO_RE.match(repo):
        raise HTTPException(status_code=422, detail="target_repo must be in 'owner/repo' format")
    branch = _validate_branch_name(base_branch, field_name="base_branch")
    return repo, branch


def _validate_dict_size(data: dict[str, Any] | None, *, field_name: str) -> dict[str, Any]:
    cleaned = dict(data or {})
    encoded = json.dumps(cleaned, default=str).encode("utf-8")
    if len(encoded) > MAX_DICT_JSON_BYTES:
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} exceeds maximum serialized size of {MAX_DICT_JSON_BYTES} bytes",
        )
    return cleaned


def _put_versioned(item: dict[str, Any], prev_version: int) -> dict[str, Any] | None:
    item["version"] = prev_version + 1
    return put_item_conditional(
        item,
        condition_expression="attribute_exists(pk) AND (#v = :prev OR attribute_not_exists(#v))",
        expression_attribute_names={"#v": "version"},
        expression_attribute_values={":prev": prev_version},
    )


@router.post("/jobs", status_code=201)
def create_dev_job(
    payload: DevJobCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Queue a new feature/fix request for autonomous planning and implementation."""
    _require_dev_owner(ctx)
    repo, base_branch = _validate_repo_and_branch(payload.target_repo, payload.base_branch)
    if payload.allow_protected_paths and payload.mode == "auto_pr":
        raise HTTPException(
            status_code=422,
            detail="allow_protected_paths=true requires mode='plan_first' with explicit approval",
        )
    metadata = _validate_dict_size(payload.metadata, field_name="metadata")

    job_id = f"feat_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    cleaned_criteria = [c.strip() for c in payload.acceptance_criteria if c.strip()][:20]
    cleaned_scope = list(dict.fromkeys(payload.scope)) or ["backend", "frontend"]

    item: dict[str, Any] = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"DEVJOB#{job_id}",
        "schema_version": DEV_JOB_SCHEMA_VERSION,
        "version": 1,
        "id": job_id,
        "owner_id": ctx.user_id,
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "rationale": payload.rationale.strip(),
        "acceptance_criteria": cleaned_criteria,
        "scope": cleaned_scope,
        "mode": payload.mode,
        "priority": payload.priority,
        "target_repo": repo,
        "base_branch": base_branch,
        "allow_protected_paths": bool(payload.allow_protected_paths),
        "source": payload.source,
        "status": "queued",
        "active_phase": "",
        "revision_target": "",
        "plan_markdown": "",
        "branch_name": "",
        "pr_url": "",
        "pr_number": None,
        "issue_url": payload.issue_url.strip(),
        "issue_number": payload.issue_number,
        "runner_id": "",
        "executor_kind": "",
        "lease_expires_at": "",
        "blocked_paths": [],
        "error": "",
        "revision_notes": [],
        "artifacts": {},
        "metadata": metadata,
        "audit_log": [],
        "created_at": now,
        "updated_at": now,
    }
    _sync_active_gsi(item, ctx.household_id)
    _append_audit(
        item,
        event="created",
        status="queued",
        actor=ctx.user_id,
        summary=f"Queued ({payload.mode}, priority={payload.priority}) via {payload.source}",
    )
    saved = put_item(item)
    return _sanitize_job(saved)


def _get_worker_status(household_id: str) -> dict[str, Any] | None:
    hb = get_item(f"HH#{household_id}", _WORKER_HEARTBEAT_SK)
    if not hb:
        return None
    last_seen_str = str(hb.get("last_seen_at") or "")
    last_dt = _parse_iso(last_seen_str)
    online = False
    age_seconds: int | None = None
    if last_dt is not None:
        age = max(0, int((datetime.now(UTC) - last_dt).total_seconds()))
        age_seconds = age
        online = age <= _WORKER_ONLINE_WINDOW_SECONDS
    return {
        "runner_id": str(hb.get("runner_id") or ""),
        "executor_kind": str(hb.get("executor_kind") or ""),
        "target_repo": str(hb.get("target_repo") or ""),
        "last_seen_at": last_seen_str,
        "age_seconds": age_seconds,
        "online": online,
    }


@router.get("/jobs")
def list_dev_jobs(
    status: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_plan: bool = Query(default=False),
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """List feature development jobs newest-first with optional status filter."""
    _require_dev_owner(ctx)
    rows = query_prefix(f"HH#{ctx.household_id}", "DEVJOB#")
    if status:
        wanted = {s.strip().lower() for s in status.split(",") if s.strip()}
        rows = [r for r in rows if str(r.get("status", "")).lower() in wanted]

    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    total = len(rows)
    sliced = rows[offset : offset + limit]
    return {
        "schema_version": DEV_JOB_SCHEMA_VERSION,
        "total": total,
        "count": len(sliced),
        "limit": limit,
        "offset": offset,
        "worker": _get_worker_status(ctx.household_id),
        "items": [_sanitize_job(r, include_plan=include_plan) for r in sliced],
    }


@router.get("/jobs/{job_id}")
def get_dev_job(
    job_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Fetch full details (including Markdown plan, PR link, and audit log) for a job."""
    _require_dev_owner(ctx)
    item = get_item(f"HH#{ctx.household_id}", f"DEVJOB#{job_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Feature job not found")
    return _sanitize_job(item, include_plan=True)


@router.post("/jobs/{job_id}/action")
def act_on_dev_job(
    job_id: str,
    payload: DevJobActionRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Apply a user lifecycle action (approve, request_revision, cancel, requeue, complete)."""
    _require_dev_owner(ctx)
    item = get_item(f"HH#{ctx.household_id}", f"DEVJOB#{job_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Feature job not found")

    prev_version = int(item.get("version") or 0)
    curr = str(item.get("status") or "")
    action = payload.action
    comment = payload.comment.strip()

    if action == "approve":
        if curr not in {"awaiting_approval", "queued", "failed"}:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot approve job in status '{curr}'",
            )
        item["status"] = "approved"
        item["revision_target"] = ""
        item["error"] = ""
        item["blocked_paths"] = []
        item["lease_expires_at"] = ""
        if payload.allow_protected_paths is not None:
            item["allow_protected_paths"] = bool(payload.allow_protected_paths)
        if comment:
            notes = list(item.get("revision_notes") or [])
            notes.append({"at": utc_now_iso(), "author": ctx.user_id, "message": comment})
            item["revision_notes"] = notes[-MAX_REVISION_NOTES:]

    elif action == "request_revision":
        if curr not in {"awaiting_approval", "pr_open", "failed", "approved"}:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot request revision for job in status '{curr}'",
            )
        if not comment:
            raise HTTPException(
                status_code=422,
                detail="comment is required when requesting a revision",
            )
        notes = list(item.get("revision_notes") or [])
        notes.append({"at": utc_now_iso(), "author": ctx.user_id, "message": comment})
        item["revision_notes"] = notes[-MAX_REVISION_NOTES:]

        if curr == "awaiting_approval":
            item["revision_target"] = "plan"
        elif curr == "pr_open" or item.get("branch_name"):
            item["revision_target"] = "revise"
        elif str(item.get("active_phase") or "") == "plan":
            item["revision_target"] = "plan"
        else:
            item["revision_target"] = "build"

        item["status"] = "needs_revision"
        item["error"] = ""
        item["blocked_paths"] = []
        item["lease_expires_at"] = ""
        if payload.allow_protected_paths is not None:
            item["allow_protected_paths"] = bool(payload.allow_protected_paths)

    elif action == "cancel":
        if curr == "completed":
            raise HTTPException(status_code=409, detail="Cannot cancel a completed job")
        item["status"] = "cancelled"
        item["lease_expires_at"] = ""
        item["active_phase"] = ""
        item["revision_target"] = ""

    elif action == "requeue":
        if curr == "completed":
            raise HTTPException(status_code=409, detail="Cannot requeue a completed job")
        item["status"] = "queued"
        item["active_phase"] = ""
        item["revision_target"] = ""
        item["branch_name"] = ""
        item["pr_url"] = ""
        item["pr_number"] = None
        item["error"] = ""
        item["blocked_paths"] = []
        item["lease_expires_at"] = ""
        if comment:
            notes = list(item.get("revision_notes") or [])
            notes.append({"at": utc_now_iso(), "author": ctx.user_id, "message": comment})
            item["revision_notes"] = notes[-MAX_REVISION_NOTES:]

    elif action == "complete":
        if curr == "cancelled":
            raise HTTPException(status_code=409, detail="Cannot complete a cancelled job")
        item["status"] = "completed"
        item["lease_expires_at"] = ""
        item["active_phase"] = ""
        item["revision_target"] = ""

    item["updated_at"] = utc_now_iso()
    _sync_active_gsi(item, ctx.household_id)
    _append_audit(
        item,
        event=f"user:{action}",
        status=str(item["status"]),
        actor=ctx.user_id,
        summary=comment or f"User action: {action}",
    )
    saved = _put_versioned(item, prev_version)
    if saved is None:
        raise HTTPException(
            status_code=409,
            detail="Job was updated concurrently; please retry action.",
        )
    return _sanitize_job(saved, include_plan=True)


def _resolve_claim_phase(job: dict[str, Any]) -> tuple[str, str]:
    prev_status = str(job.get("status") or "queued")
    mode = str(job.get("mode") or "plan_first")

    if prev_status == "queued":
        if mode == "plan_first":
            return "plan", "planning"
        return "build", "building"

    if prev_status == "planning":
        return "plan", "planning"

    if prev_status == "needs_revision":
        target = str(job.get("revision_target") or "")
        if target == "plan":
            return "plan", "planning"
        if target == "revise" or job.get("branch_name"):
            return "revise", "building"
        if not job.get("plan_markdown") and mode == "plan_first":
            return "plan", "planning"
        return "build", "building"

    if prev_status == "building":
        if str(job.get("active_phase") or "") == "revise" or job.get("branch_name"):
            return "revise", "building"
        return "build", "building"

    # approved
    if job.get("branch_name"):
        return "revise", "building"
    return "build", "building"


@router.post("/jobs/claim")
def claim_next_dev_job(
    payload: DevJobClaimRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Atomically claim the highest-priority actionable job via conditional DynamoDB write."""
    _require_dev_owner(ctx)
    now = datetime.now(UTC)
    target_repo = payload.target_repo.strip()
    put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": _WORKER_HEARTBEAT_SK,
            "runner_id": payload.runner_id,
            "executor_kind": payload.executor_kind,
            "target_repo": target_repo,
            "last_seen_at": now.isoformat(),
        }
    )
    rows = query_gsi1(_active_gsi_pk(ctx.household_id))

    candidates: list[dict[str, Any]] = []
    for r in rows:
        if str(r.get("target_repo") or "hk1997/arca") != target_repo:
            continue
        st = str(r.get("status") or "")
        if st in _CLAIMABLE_STATUSES:
            candidates.append(r)
        elif st in _ACTIVE_LEASE_STATUSES and _is_lease_expired(r, now):
            candidates.append(r)

    if not candidates:
        return {"claimed": False, "phase": None, "job": None}

    candidates.sort(
        key=lambda r: (
            _PRIORITY_RANK.get(str(r.get("priority") or "medium"), 1),
            str(r.get("created_at") or ""),
        )
    )

    lease_exp = (now + timedelta(seconds=payload.lease_seconds)).isoformat()
    for candidate in candidates:
        job = dict(candidate)
        prev_version = int(job.get("version") or 0)
        prev_status = str(job.get("status") or "queued")
        phase, next_status = _resolve_claim_phase(job)

        job["status"] = next_status
        job["active_phase"] = phase
        job["revision_target"] = ""
        job["runner_id"] = payload.runner_id
        job["executor_kind"] = payload.executor_kind
        job["lease_expires_at"] = lease_exp
        job["updated_at"] = now.isoformat()
        _sync_active_gsi(job, ctx.household_id)
        _append_audit(
            job,
            event="claimed",
            status=next_status,
            actor=payload.runner_id,
            summary=f"Claimed ({phase}) by {payload.executor_kind} from {prev_status}",
        )
        saved = _put_versioned(job, prev_version)
        if saved is not None:
            return {
                "claimed": True,
                "phase": phase,
                "job": _sanitize_job(saved, include_plan=True),
            }

    return {"claimed": False, "phase": None, "job": None}


@router.post("/jobs/{job_id}/runner-update")
def runner_update_dev_job(
    job_id: str,
    payload: DevJobRunnerUpdate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Report execution progress, plan, PR URL, blocked paths, or failure from an active runner."""
    _require_dev_owner(ctx)
    item = get_item(f"HH#{ctx.household_id}", f"DEVJOB#{job_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Feature job not found")

    prev_version = int(item.get("version") or 0)
    curr_status = str(item.get("status") or "")
    allowed_next = _RUNNER_ALLOWED_TRANSITIONS.get(curr_status)
    if not allowed_next or payload.status not in allowed_next:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Runner cannot transition job from '{curr_status}' to '{payload.status}'"
            ),
        )

    active_runner = str(item.get("runner_id") or "")
    if not active_runner or active_runner != payload.runner_id:
        raise HTTPException(
            status_code=409,
            detail=f"Job is not leased by runner '{payload.runner_id}'",
        )

    now = datetime.now(UTC)
    if _is_lease_expired(item, now):
        raise HTTPException(
            status_code=409,
            detail="Runner lease has expired; reclaim job before reporting updates.",
        )

    if payload.branch_name is not None and payload.branch_name.strip():
        item["branch_name"] = _validate_branch_name(
            payload.branch_name, field_name="branch_name"
        )
    if payload.artifacts is not None:
        merged_artifacts = dict(item.get("artifacts") or {})
        merged_artifacts.update(payload.artifacts)
        item["artifacts"] = _validate_dict_size(merged_artifacts, field_name="artifacts")

    item["status"] = payload.status
    if payload.plan_markdown is not None:
        item["plan_markdown"] = payload.plan_markdown
    if payload.pr_url is not None:
        item["pr_url"] = payload.pr_url.strip()
    if payload.pr_number is not None:
        item["pr_number"] = payload.pr_number
    if payload.issue_url is not None:
        item["issue_url"] = payload.issue_url.strip()
    if payload.issue_number is not None:
        item["issue_number"] = payload.issue_number
    if payload.blocked_paths is not None:
        item["blocked_paths"] = [p.strip() for p in payload.blocked_paths if p.strip()]
    if payload.error is not None:
        item["error"] = payload.error.strip()

    if payload.status in {"awaiting_approval", "pr_open", "failed"}:
        item["lease_expires_at"] = ""
    elif payload.extend_lease_seconds:
        item["lease_expires_at"] = (
            now + timedelta(seconds=payload.extend_lease_seconds)
        ).isoformat()

    item["updated_at"] = now.isoformat()
    _sync_active_gsi(item, ctx.household_id)
    _append_audit(
        item,
        event="runner_update",
        status=payload.status,
        actor=payload.runner_id,
        summary=payload.summary or payload.error or f"Status -> {payload.status}",
    )
    saved = _put_versioned(item, prev_version)
    if saved is None:
        raise HTTPException(
            status_code=409,
            detail="Job was updated concurrently; runner update rejected.",
        )
    return _sanitize_job(saved, include_plan=True)
