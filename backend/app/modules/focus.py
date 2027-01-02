"""Goal Mind Map Phase 2: Huberman Neuroscience & Focus Execution Layer.

Persists ultradian focus sprints (`FOCUSSPRINT#{date}#{sprint_id}` under `HH#{household_id}`),
evaluates intermittent Dopamine RPE reinforcement (variable-ratio, never static streak confetti),
computes daily ultradian cognitive + physical load guardrails across scheduled high-friction
Leaf Nodes, completed sprints, and Second Brain workouts, and manages Milestone Pre-Mortems.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db import get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    CurrencyCode,
    FocusSprintCreate,
    MilestonePremortemUpdate,
    utc_now_iso,
)
from app.modules import brain, goal_map

router = APIRouter(prefix="/api/v1", tags=["focus"])

_REINFORCEMENT_MESSAGES: dict[str, list[str]] = {
    "milestone_breakthrough": [
        (
            "Milestone completed through deliberate friction. Notice the effort itself—"
            "that is where neuroplasticity locks in."
        ),
        (
            "Every action under this milestone is now complete. Take 10 minutes of quiet "
            "decompression before switching context."
        ),
    ],
    "friction_mastery": [
        (
            "High-friction sprint completed despite resistance. Staying engaged during cognitive "
            "strain is the exact signal that drives dopaminergic adaptation."
        ),
        (
            "You leaned directly into elevated friction and finished the bout. Anchor this "
            "feeling of effort rather than external rewards."
        ),
    ],
    "deep_focus_pulse": [
        (
            "Clean ultradian focus bout logged. Step away from screens for 15-20 minutes "
            "(NSDR or optic flow walk) to consolidate memory."
        ),
        (
            "Solid foveal focus block completed. Let your visual system defocus to panoramic "
            "vision during recovery."
        ),
    ],
}


def _visible_sprints(
    items: list[dict[str, Any]],
    ctx: AuthContext,
    scope: Literal["solo", "household"] = "solo",
) -> list[dict[str, Any]]:
    visible: list[dict[str, Any]] = []
    for item in items:
        owner = str(item.get("owner_id") or "")
        vis = str(item.get("visibility") or "solo")
        if vis == "solo":
            if owner == ctx.user_id:
                visible.append(item)
        else:
            if scope == "solo":
                if owner == ctx.user_id:
                    visible.append(item)
            else:
                visible.append(item)
    return visible


def evaluate_dopamine_reinforcement(
    *,
    sprint_id: str,
    status: str,
    effort_rpe: int | None,
    friction_note: str,
    milestone_completed: bool,
) -> dict[str, Any]:
    """Deterministic variable-ratio Dopamine RPE reinforcement evaluator.

    Produces intermittent reinforcement (never constant every-session streak badges) using
    a SHA-256 hash of `sprint_id` so production is variably intermittent while tests remain
    100% deterministic.
    """
    if status != "completed":
        return {"triggered": False, "cue_type": None, "message": None}

    digest = hashlib.sha256(f"arca-rpe:{sprint_id}".encode()).digest()
    roll = int.from_bytes(digest[:4], "big") / float(2**32)
    msg_idx = digest[4]

    threshold = 0.35
    if effort_rpe is not None and effort_rpe >= 7:
        threshold += 0.20
    if friction_note.strip():
        threshold += 0.05
    if milestone_completed:
        threshold = max(threshold, 0.70)

    if roll >= threshold:
        return {"triggered": False, "cue_type": None, "message": None}

    if milestone_completed:
        cue_type = "milestone_breakthrough"
    elif effort_rpe is not None and effort_rpe >= 7:
        cue_type = "friction_mastery"
    else:
        cue_type = "deep_focus_pulse"

    pool = _REINFORCEMENT_MESSAGES[cue_type]
    message = pool[msg_idx % len(pool)]
    return {"triggered": True, "cue_type": cue_type, "message": message}


def _extract_utc_hour(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    raw = iso_ts.strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC)
        return parsed.hour
    except ValueError:
        return None


def _build_day_load(
    *,
    day_iso: str,
    day_sprints: list[dict[str, Any]],
    visible_nodes: list[dict[str, Any]],
    day_workouts: list[dict[str, Any]],
) -> dict[str, Any]:
    completed_sprints = [
        s for s in day_sprints if str(s.get("status") or "completed") == "completed"
    ]
    completed_count = len(completed_sprints)
    focus_minutes = sum(int(s.get("duration_minutes") or 0) for s in day_sprints)

    sprints_by_node: dict[str, int] = {}
    for sp in completed_sprints:
        nid = str(sp.get("node_id") or "")
        if nid:
            sprints_by_node[nid] = sprints_by_node.get(nid, 0) + 1

    scheduled_high_friction_nodes: list[dict[str, Any]] = []
    remaining_scheduled_bouts = 0
    for node in visible_nodes:
        if str(node.get("tier") or "") != "leaf":
            continue
        if str(node.get("status") or "active") != "active":
            continue
        if str(node.get("friction_level") or "medium") != "high":
            continue
        sched = str(node.get("scheduled_date") or "")[:10]
        if sched != day_iso:
            continue
        nid = str(node.get("id") or "")
        est = max(1, int(node.get("estimated_sprints") or 1))
        already_done = sprints_by_node.get(nid, 0)
        rem = max(0, est - already_done)
        remaining_scheduled_bouts += rem
        scheduled_high_friction_nodes.append(
            {
                "id": nid,
                "title": str(node.get("title") or ""),
                "estimated_sprints": est,
                "remaining_sprints": rem,
            }
        )

    deep_cognitive_bouts = completed_count + remaining_scheduled_bouts
    workout_count = len(day_workouts)
    total_load_bouts = deep_cognitive_bouts + workout_count

    load_status: Literal["optimal", "caution", "overloaded"]
    nudge: str | None = None
    if deep_cognitive_bouts > 3 or (deep_cognitive_bouts >= 3 and workout_count >= 1):
        load_status = "overloaded"
        nudge = (
            f"Ultradian overload risk on {day_iso}: {deep_cognitive_bouts} deep cognitive bouts"
            + (f" + {workout_count} workout(s)" if workout_count else "")
            + ". Defer extra high-friction work, switch to low-friction admin tasks, "
            "or take a 20-minute NSDR / walk."
        )
    elif deep_cognitive_bouts == 3 or (deep_cognitive_bouts == 2 and workout_count >= 1):
        load_status = "caution"
        nudge = (
            f"Approaching daily biological limit on {day_iso}: {deep_cognitive_bouts} deep "
            "cognitive bouts"
            + (f" + {workout_count} workout(s)" if workout_count else "")
            + ". Protect recovery with a 20-minute NSDR break before adding another intense block."
        )
    else:
        load_status = "optimal"

    return {
        "date": day_iso,
        "completed_sprints": completed_count,
        "focus_minutes": focus_minutes,
        "scheduled_high_friction_leaves": len(scheduled_high_friction_nodes),
        "remaining_scheduled_bouts": remaining_scheduled_bouts,
        "deep_cognitive_bouts": deep_cognitive_bouts,
        "brain_workouts": workout_count,
        "total_load_bouts": total_load_bouts,
        "load_status": load_status,
        "nudge": nudge,
        "scheduled_nodes": scheduled_high_friction_nodes,
    }


def _compute_telemetry_for_scope(
    *,
    pk: str,
    ctx: AuthContext,
    scope: Literal["solo", "household"],
    days: int,
    target_date: str,
) -> dict[str, Any]:
    target_dt = datetime.strptime(target_date, "%Y-%m-%d").date()
    start_dt = target_dt - timedelta(days=days - 1)
    start_iso = start_dt.isoformat()

    raw_sprints = query_prefix(pk, "FOCUSSPRINT#")
    visible_sprints = _visible_sprints(raw_sprints, ctx, scope=scope)
    window_sprints = [
        s
        for s in visible_sprints
        if start_iso <= str(s.get("date") or "")[:10] <= target_date
    ]
    window_sprints.sort(
        key=lambda s: (
            str(s.get("date") or ""),
            str(s.get("completed_at") or s.get("created_at") or ""),
        ),
        reverse=True,
    )

    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    visible_nodes = goal_map._visible_nodes(raw_nodes, ctx, scope=scope)
    visible_nodes = [n for n in visible_nodes if str(n.get("status") or "active") != "archived"]

    raw_brain = query_prefix(pk, "BRAIN#")
    visible_brain = brain._visible_items(raw_brain, ctx, scope=scope)
    window_workouts = [
        b
        for b in visible_brain
        if b.get("type") == "workout"
        and str(b.get("status") or "active") != "archived"
        and start_iso <= str(b.get("date") or "")[:10] <= target_date
    ]

    # Group by date
    sprints_by_day: dict[str, list[dict[str, Any]]] = {}
    for sp in window_sprints:
        d = str(sp.get("date") or "")[:10]
        if d:
            sprints_by_day.setdefault(d, []).append(sp)

    workouts_by_day: dict[str, list[dict[str, Any]]] = {}
    for wk in window_workouts:
        d = str(wk.get("date") or "")[:10]
        if d:
            workouts_by_day.setdefault(d, []).append(wk)

    scheduled_days: set[str] = set()
    for node in visible_nodes:
        if (
            str(node.get("tier") or "") == "leaf"
            and str(node.get("status") or "active") == "active"
            and str(node.get("friction_level") or "medium") == "high"
        ):
            sched = str(node.get("scheduled_date") or "")[:10]
            if sched and start_iso <= sched <= target_date:
                scheduled_days.add(sched)

    active_days = sorted(
        set(sprints_by_day.keys()) | set(workouts_by_day.keys()) | scheduled_days | {target_date},
        reverse=True,
    )

    daily_load: list[dict[str, Any]] = []
    target_day_load: dict[str, Any] | None = None
    for d in active_days:
        point = _build_day_load(
            day_iso=d,
            day_sprints=sprints_by_day.get(d, []),
            visible_nodes=visible_nodes,
            day_workouts=workouts_by_day.get(d, []),
        )
        daily_load.append(point)
        if d == target_date:
            target_day_load = point

    assert target_day_load is not None

    overloaded_days = [
        d for d in daily_load if d["load_status"] in ("caution", "overloaded")
    ]

    total_sprints = len(window_sprints)
    completed_list = [
        s for s in window_sprints if str(s.get("status") or "completed") == "completed"
    ]
    aborted_count = total_sprints - len(completed_list)
    total_focus_minutes = sum(int(s.get("duration_minutes") or 0) for s in window_sprints)
    rpe_vals = [int(s["effort_rpe"]) for s in window_sprints if s.get("effort_rpe") is not None]
    avg_rpe = round(sum(rpe_vals) / len(rpe_vals), 2) if rpe_vals else None
    completion_rate = (
        round((len(completed_list) / total_sprints) * 100.0, 1) if total_sprints else 0.0
    )
    avg_minutes = round(total_focus_minutes / total_sprints, 1) if total_sprints else 0.0
    reinforcements_triggered = sum(1 for s in window_sprints if s.get("reinforcement_triggered"))

    # Peak completion hour buckets (UTC)
    hour_buckets: dict[int, list[dict[str, Any]]] = {}
    for sp in completed_list:
        ts_val = str(sp.get("completed_at") or sp.get("started_at") or sp.get("created_at") or "")
        hr = _extract_utc_hour(ts_val)
        if hr is not None:
            hour_buckets.setdefault(hr, []).append(sp)

    peak_hours: list[dict[str, Any]] = []
    for hr, bucket in hour_buckets.items():
        b_rpes = [int(s["effort_rpe"]) for s in bucket if s.get("effort_rpe") is not None]
        peak_hours.append(
            {
                "hour": hr,
                "label": f"{hr:02d}:00 UTC",
                "count": len(bucket),
                "avg_rpe": round(sum(b_rpes) / len(b_rpes), 2) if b_rpes else None,
            }
        )
    peak_hours.sort(key=lambda item: (-item["count"], item["hour"]))

    friction_logs = [
        {
            "sprint_id": str(s.get("id") or ""),
            "node_id": str(s.get("node_id") or ""),
            "node_title": str(s.get("node_title") or ""),
            "date": str(s.get("date") or ""),
            "duration_minutes": int(s.get("duration_minutes") or 0),
            "status": str(s.get("status") or "completed"),
            "effort_rpe": s.get("effort_rpe"),
            "friction_note": str(s.get("friction_note") or ""),
            "reinforcement_triggered": bool(s.get("reinforcement_triggered")),
        }
        for s in window_sprints
        if str(s.get("friction_note") or "").strip() or s.get("effort_rpe") is not None
    ][:25]

    recovery_nudge = target_day_load["nudge"] or (
        overloaded_days[0]["nudge"] if overloaded_days else None
    )

    return {
        "scope": scope,
        "window_days": days,
        "target_date": target_date,
        "summary": {
            "total_sprints": total_sprints,
            "completed_sprints": len(completed_list),
            "aborted_sprints": aborted_count,
            "completion_rate_pct": completion_rate,
            "total_focus_minutes": total_focus_minutes,
            "avg_sprint_minutes": avg_minutes,
            "avg_effort_rpe": avg_rpe,
            "reinforcements_triggered": reinforcements_triggered,
            "workouts_in_window": len(window_workouts),
        },
        "target_day_load": target_day_load,
        "peak_hours": peak_hours[:6],
        "friction_logs": friction_logs,
        "daily_load": daily_load,
        "overloaded_days": overloaded_days,
        "recovery_nudge": recovery_nudge,
        "computed_at": utc_now_iso(),
    }


@router.patch("/goal-map/nodes/{node_id}/premortem")
def update_milestone_premortem(
    node_id: str,
    payload: MilestonePremortemUpdate,
    currency: CurrencyCode = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Update Foreshadowing Failure / Pre-Mortem fields on a Milestone Node."""
    pk = f"HH#{ctx.household_id}"
    existing = get_item(pk, f"GOALMAP#NODE#{node_id}")
    if not existing or not goal_map._can_access_node(existing, ctx):
        raise HTTPException(status_code=404, detail="Goal node not found")
    if str(existing.get("tier") or "") != "milestone":
        raise HTTPException(
            status_code=400,
            detail="Pre-mortem failure protocols can only be attached to milestone nodes",
        )

    updated = dict(existing)
    updated["likely_failure_point"] = payload.likely_failure_point
    updated["recovery_rule"] = payload.recovery_rule
    updated["updated_at"] = utc_now_iso()
    saved = put_item(updated)

    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    nodes_by_id = {str(n["id"]): n for n in raw_nodes}
    nodes_by_id[node_id] = saved
    graph = goal_map._resolve_graph(
        raw_nodes=list(nodes_by_id.values()),
        ctx=ctx,
        scope="household",
        currency=currency,
        include_archived=True,
    )
    return next((n for n in graph["nodes"] if n["id"] == node_id), saved)


@router.post("/focus/sprints")
def create_focus_sprint(
    payload: FocusSprintCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Persist an ultradian focus sprint linked to a Goal Mind Map Leaf Node."""
    pk = f"HH#{ctx.household_id}"
    node = get_item(pk, f"GOALMAP#NODE#{payload.node_id}")
    if not node or not goal_map._can_access_node(node, ctx):
        raise HTTPException(status_code=404, detail="Linked goal node not found")

    now = utc_now_iso()
    sprint_date = payload.date or datetime.now(UTC).strftime("%Y-%m-%d")
    sprint_id = f"fsp_{uuid.uuid4().hex[:10]}"
    completed_at = payload.completed_at or now
    started_at = payload.started_at or (
        datetime.now(UTC) - timedelta(minutes=payload.duration_minutes)
    ).isoformat()

    updated_node = dict(node)
    milestone_completed = False
    if payload.mark_leaf_done and payload.status == "completed":
        updated_node["status"] = "completed"
        updated_node["updated_at"] = now
        put_item(updated_node)

        parent_id = updated_node.get("parent_id")
        if parent_id:
            all_nodes = query_prefix(pk, "GOALMAP#NODE#")
            parent_node = next((n for n in all_nodes if str(n.get("id")) == str(parent_id)), None)
            if parent_node and str(parent_node.get("tier") or "") == "milestone":
                siblings = [
                    n
                    for n in all_nodes
                    if str(n.get("parent_id") or "") == str(parent_id)
                    and str(n.get("tier") or "") == "leaf"
                    and str(n.get("status") or "active") != "archived"
                ]
                if siblings and all(
                    (str(s.get("id")) == payload.node_id or str(s.get("status")) == "completed")
                    for s in siblings
                ):
                    milestone_completed = True

    reinforcement = evaluate_dopamine_reinforcement(
        sprint_id=sprint_id,
        status=payload.status,
        effort_rpe=payload.effort_rpe,
        friction_note=payload.friction_note,
        milestone_completed=milestone_completed,
    )

    sprint_item: dict[str, Any] = {
        "pk": pk,
        "sk": f"FOCUSSPRINT#{sprint_date}#{sprint_id}",
        "id": sprint_id,
        "owner_id": ctx.user_id,
        "visibility": str(updated_node.get("visibility") or "solo"),
        "node_id": payload.node_id,
        "node_title": str(updated_node.get("title") or ""),
        "parent_milestone_id": updated_node.get("parent_id"),
        "date": sprint_date,
        "started_at": started_at,
        "completed_at": completed_at,
        "planned_minutes": payload.planned_minutes,
        "duration_minutes": payload.duration_minutes,
        "status": payload.status,
        "friction_level": str(updated_node.get("friction_level") or "medium"),
        "effort_rpe": payload.effort_rpe,
        "friction_note": payload.friction_note,
        "reinforcement_triggered": bool(reinforcement["triggered"]),
        "reinforcement_cue_type": reinforcement["cue_type"],
        "reinforcement_message": reinforcement["message"],
        "created_at": now,
    }
    saved_sprint = put_item(sprint_item)

    telemetry = _compute_telemetry_for_scope(
        pk=pk,
        ctx=ctx,
        scope="solo",
        days=1,
        target_date=sprint_date,
    )

    return {
        "sprint": saved_sprint,
        "leaf_node": {
            "id": str(updated_node["id"]),
            "title": str(updated_node.get("title") or ""),
            "status": str(updated_node.get("status") or "active"),
            "friction_level": str(updated_node.get("friction_level") or "medium"),
            "scheduled_date": updated_node.get("scheduled_date"),
        },
        "reinforcement": reinforcement,
        "daily_load": telemetry["target_day_load"],
    }


@router.get("/focus/sprints")
def list_focus_sprints(
    date: str | None = None,
    days: int = Query(default=14, ge=1, le=90),
    node_id: str | None = None,
    scope: Literal["solo", "household"] = "solo",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """List ultradian focus sprints filtered by date/window, linked node, and scope."""
    pk = f"HH#{ctx.household_id}"
    prefix = f"FOCUSSPRINT#{date}#" if date else "FOCUSSPRINT#"
    raw_items = query_prefix(pk, prefix)
    visible = _visible_sprints(raw_items, ctx, scope=scope)

    if not date:
        today = datetime.now(UTC).date()
        start_iso = (today - timedelta(days=days - 1)).isoformat()
        visible = [s for s in visible if str(s.get("date") or "")[:10] >= start_iso]

    if node_id:
        clean_nid = node_id.strip()
        visible = [s for s in visible if str(s.get("node_id") or "") == clean_nid]

    visible.sort(
        key=lambda s: (
            str(s.get("date") or ""),
            str(s.get("completed_at") or s.get("created_at") or ""),
        ),
        reverse=True,
    )
    return {"count": len(visible), "items": visible}


@router.get("/focus/telemetry")
def get_focus_telemetry(
    days: int = Query(default=14, ge=1, le=90),
    target_date: str | None = None,
    scope: Literal["solo", "household"] = "solo",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Return Huberman focus telemetry, friction logs, and ultradian overload guardrails."""
    clean_target = (target_date or "").strip()
    if clean_target:
        try:
            datetime.strptime(clean_target, "%Y-%m-%d")
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="target_date must be formatted as YYYY-MM-DD"
            ) from exc
    else:
        clean_target = datetime.now(UTC).strftime("%Y-%m-%d")

    return _compute_telemetry_for_scope(
        pk=f"HH#{ctx.household_id}",
        ctx=ctx,
        scope=scope,
        days=days,
        target_date=clean_target,
    )
