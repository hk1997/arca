"""Goal Mind Map Phase 3: HBR Strategy, Alignment Lens & Executive Reviews.

Implements Harvard Business Review (HBR) strategic disciplines directly on top of
Arca's Living Goal Graph (`GOALMAP#NODE#`):
- Porter Strategic Trade-Off allocation & over-allocated pillar capacity audits
- Leading vs. Lagging indicator verification (flagging unwired lagging milestones)
- Orphan Work detection & resolution across open Second Brain todos + weekly sweeps
- Quarterly Double-Loop Executive Review synthesis & optional Second Brain archival
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db import get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    BrainItemUpsert,
    CurrencyCode,
    ExecutiveReviewGenerateRequest,
    OrphanResolveRequest,
    utc_now_iso,
)
from app.modules import brain, focus, goal_map

router = APIRouter(prefix="/api/v1", tags=["goal-strategy"])

MAX_ACTIVE_MILESTONES_PER_PILLAR = 4
MAX_ACTIVE_LEAVES_PER_PILLAR = 8
MAX_OPEN_TODOS_PER_PILLAR = 8


def _current_quarter(now: datetime | None = None) -> str:
    dt = now or datetime.now(UTC)
    q = (dt.month - 1) // 3 + 1
    return f"{dt.year}-Q{q}"


def _visible_scoped_records(
    items: list[dict[str, Any]],
    ctx: AuthContext,
    scope: Literal["solo", "household"],
    *,
    owner_field: str = "owner_id",
) -> list[dict[str, Any]]:
    visible: list[dict[str, Any]] = []
    for item in items:
        owner = str(item.get(owner_field) or "")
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


def _ancestor_pillar(
    node: dict[str, Any],
    nodes_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    cursor: dict[str, Any] | None = node
    seen: set[str] = set()
    while cursor:
        cid = str(cursor.get("id") or "")
        if cid in seen:
            break
        seen.add(cid)
        if str(cursor.get("tier") or "") == "pillar":
            return cursor
        pid = cursor.get("parent_id")
        cursor = nodes_by_id.get(str(pid)) if pid else None
    return None


def _collect_todo_links(
    active_nodes: list[dict[str, Any]],
    open_todos: list[dict[str, Any]],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Map open todo IDs <-> linked non-archived Goal Mind Map node IDs."""
    active_node_ids = {str(n["id"]) for n in active_nodes}
    todo_to_nodes: dict[str, set[str]] = {str(t["id"]): set() for t in open_todos}
    node_to_todos: dict[str, set[str]] = {nid: set() for nid in active_node_ids}

    # 1. Explicit metadata.goal_node_id links stored on Second Brain todos
    for todo in open_todos:
        tid = str(todo["id"])
        meta = todo.get("metadata") if isinstance(todo.get("metadata"), dict) else {}
        linked_nid = str(meta.get("goal_node_id") or "").strip() if isinstance(meta, dict) else ""
        if linked_nid and linked_nid in active_node_ids:
            todo_to_nodes[tid].add(linked_nid)
            node_to_todos[linked_nid].add(tid)

    # 2. Reverse lookup from Goal Mind Map `brain_todo` bindings (direct ID or tag group)
    for node in active_nodes:
        nid = str(node["id"])
        binding = node.get("binding")
        if not isinstance(binding, dict) or binding.get("kind") != "brain_todo":
            continue
        ent_id = str(binding.get("entity_id") or "").strip()
        if ent_id and ent_id in todo_to_nodes:
            todo_to_nodes[ent_id].add(nid)
            node_to_todos[nid].add(ent_id)
        todo_tag = str(binding.get("todo_tag") or "").strip().lower().lstrip("#")
        if todo_tag:
            for todo in open_todos:
                tid = str(todo["id"])
                tags = {str(t).lower() for t in (todo.get("tags") or [])}
                if todo_tag in tags:
                    todo_to_nodes[tid].add(nid)
                    node_to_todos[nid].add(tid)

    return todo_to_nodes, node_to_todos


def compute_alignment_audit(
    *,
    ctx: AuthContext,
    scope: Literal["solo", "household"] = "household",
    currency: CurrencyCode = "GBP",
) -> dict[str, Any]:
    """Run all HBR strategic alignment checks in one pass."""
    pk = f"HH#{ctx.household_id}"
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")

    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    resolved_graph = goal_map._resolve_graph(
        raw_nodes=raw_nodes,
        ctx=ctx,
        scope=scope,
        currency=currency,
        lens="alignment",
        include_archived=True,
    )
    all_nodes: list[dict[str, Any]] = resolved_graph["nodes"]
    nodes_by_id = {str(n["id"]): n for n in all_nodes}
    non_archived_nodes = [n for n in all_nodes if str(n.get("status") or "active") != "archived"]

    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    for n in non_archived_nodes:
        pid = str(n.get("parent_id") or "")
        if pid:
            children_by_parent.setdefault(pid, []).append(n)

    raw_brain = query_prefix(pk, "BRAIN#")
    visible_brain = brain._visible_items(raw_brain, ctx, scope=scope)
    open_todos = sorted(
        [i for i in visible_brain if i.get("type") == "todo" and i.get("status") == "open"],
        key=brain._todo_sort_key,
    )

    todo_to_nodes, node_to_todos = _collect_todo_links(non_archived_nodes, open_todos)

    # 1. Branch Allocation & Capacity Audit (Porter Framework)
    active_pillars: list[dict[str, Any]] = []
    maintenance_pillars: list[dict[str, Any]] = []
    archived_pillars: list[dict[str, Any]] = []
    overallocated_pillars: list[dict[str, Any]] = []

    def _subtree_ids(root_id: str) -> set[str]:
        collected: set[str] = {root_id}
        queue = [root_id]
        while queue:
            curr = queue.pop(0)
            for child in children_by_parent.get(curr, []):
                cid = str(child["id"])
                if cid not in collected:
                    collected.add(cid)
                    queue.append(cid)
        return collected

    for node in all_nodes:
        if str(node.get("tier") or "") != "pillar":
            continue
        pid = str(node["id"])
        pstate = goal_map._effective_pillar_state(node)
        if str(node.get("status") or "active") == "archived" or pstate == "archived":
            archived_pillars.append(
                {
                    "id": pid,
                    "title": str(node.get("title") or ""),
                    "pillar_state": "archived",
                    "health": node.get("health", "neutral"),
                    "progress_pct": (node.get("telemetry") or {}).get("progress_pct"),
                }
            )
            continue

        subtree = _subtree_ids(pid)
        active_milestones = sum(
            1
            for nid in subtree
            if nid != pid
            and str(nodes_by_id[nid].get("tier") or "") == "milestone"
            and str(nodes_by_id[nid].get("status") or "active") == "active"
        )
        active_leaves = sum(
            1
            for nid in subtree
            if nid != pid
            and str(nodes_by_id[nid].get("tier") or "") == "leaf"
            and str(nodes_by_id[nid].get("status") or "active") == "active"
        )
        linked_todo_ids: set[str] = set()
        for nid in subtree:
            linked_todo_ids.update(node_to_todos.get(nid, set()))

        warnings: list[str] = []
        if active_milestones > MAX_ACTIVE_MILESTONES_PER_PILLAR:
            warnings.append(
                f"{active_milestones} active milestones (recommended max "
                f"{MAX_ACTIVE_MILESTONES_PER_PILLAR})"
            )
        if active_leaves > MAX_ACTIVE_LEAVES_PER_PILLAR:
            warnings.append(
                f"{active_leaves} active actions (recommended max {MAX_ACTIVE_LEAVES_PER_PILLAR})"
            )
        if len(linked_todo_ids) > MAX_OPEN_TODOS_PER_PILLAR:
            warnings.append(
                f"{len(linked_todo_ids)} open linked todos (recommended max "
                f"{MAX_OPEN_TODOS_PER_PILLAR})"
            )

        is_overallocated = bool(warnings)
        summary = {
            "id": pid,
            "title": str(node.get("title") or ""),
            "pillar_state": pstate,
            "health": node.get("health", "neutral"),
            "progress_pct": (node.get("telemetry") or {}).get("progress_pct"),
            "active_milestones": active_milestones,
            "active_leaves": active_leaves,
            "open_linked_todos": len(linked_todo_ids),
            "overallocated": is_overallocated,
            "warnings": warnings,
            "override_rationale": node.get("override_rationale"),
        }
        if pstate == "maintenance":
            maintenance_pillars.append(summary)
        else:
            active_pillars.append(summary)
            if is_overallocated:
                overallocated_pillars.append(summary)

    over_cap = len(active_pillars) > goal_map.ACTIVE_PILLAR_CAP
    capacity_warnings: list[str] = []
    if over_cap:
        capacity_warnings.append(
            f"{len(active_pillars)} active primary branches exceed Porter's "
            f"{goal_map.ACTIVE_PILLAR_CAP}-branch focus cap. Move a branch to maintenance mode."
        )
    for op in overallocated_pillars:
        capacity_warnings.append(f"'{op['title']}' is over-allocated: {'; '.join(op['warnings'])}.")

    # 2. Leading vs. Lagging Indicator Audit
    unwired_lagging_milestones: list[dict[str, Any]] = []
    wired_lagging_count = 0
    leading_milestone_count = 0

    for node in non_archived_nodes:
        if str(node.get("tier") or "") != "milestone":
            continue
        status = str(node.get("status") or "active")
        if status == "completed":
            continue
        pillar = _ancestor_pillar(node, nodes_by_id)
        if pillar and goal_map._effective_pillar_state(pillar) == "archived":
            continue

        ind_type = goal_map._effective_indicator_type(node)
        if ind_type == "leading":
            leading_milestone_count += 1
            continue
        if ind_type != "lagging":
            continue

        nid = str(node["id"])
        child_leaves = [
            c
            for c in children_by_parent.get(nid, [])
            if str(c.get("tier") or "") == "leaf"
            and str(c.get("status") or "active") in {"active", "completed"}
            and goal_map._effective_indicator_type(c) == "leading"
        ]
        if child_leaves:
            wired_lagging_count += 1
        else:
            unwired_lagging_milestones.append(
                {
                    "id": nid,
                    "title": str(node.get("title") or ""),
                    "parent_id": node.get("parent_id"),
                    "pillar_id": str(pillar["id"]) if pillar else None,
                    "pillar_title": str(pillar.get("title") or "") if pillar else None,
                    "indicator_type": "lagging",
                    "health": node.get("health", "neutral"),
                    "progress_pct": (node.get("telemetry") or {}).get("progress_pct"),
                    "due_date": node.get("due_date"),
                    "reason": (
                        "Lagging milestone has no connected controllable leading Leaf Node."
                    ),
                }
            )

    # 3. Orphan Work Detection across open Second Brain todos
    orphan_todos: list[dict[str, Any]] = []
    linked_todos_count = 0
    for todo in open_todos:
        tid = str(todo["id"])
        if todo_to_nodes.get(tid):
            linked_todos_count += 1
            continue
        meta = todo.get("metadata") if isinstance(todo.get("metadata"), dict) else {}
        due = str(todo.get("date") or "")[:10] or None
        orphan_todos.append(
            {
                "id": tid,
                "title": str(todo.get("title") or ""),
                "content": str(todo.get("content") or ""),
                "date": due,
                "is_overdue": bool(due and due < today_iso),
                "priority": str(meta.get("priority") or "medium")
                if isinstance(meta, dict)
                else "medium",
                "tags": list(todo.get("tags") or []),
                "visibility": str(todo.get("visibility") or "solo"),
                "deferral_count": int(meta.get("deferral_count") or 0)
                if isinstance(meta, dict)
                else 0,
            }
        )

    open_todos_count = len(open_todos)
    orphan_count = len(orphan_todos)
    orphan_ratio_pct = (
        round((orphan_count / open_todos_count) * 100.0, 1) if open_todos_count > 0 else 0.0
    )

    # 4. Trade-Off History & Latest Weekly Sweep
    raw_tradeoffs = query_prefix(pk, "GOALMAP#TRADEOFF#", scan_index_forward=False)
    visible_tradeoffs = _visible_scoped_records(
        raw_tradeoffs, ctx, scope, owner_field="actor_id"
    )[:20]
    latest_sweep = get_item(pk, "GOALMAP#SWEEP#LATEST")

    # 5. Deterministic HBR Alignment Score (0..100)
    score = 100
    if over_cap:
        score -= min(30, (len(active_pillars) - goal_map.ACTIVE_PILLAR_CAP) * 15)
    score -= min(20, len(overallocated_pillars) * 10)
    score -= min(36, len(unwired_lagging_milestones) * 12)
    score -= min(25, int(round(orphan_ratio_pct * 0.25)))
    alignment_score = max(0, min(100, score))

    return {
        "scope": scope,
        "currency": currency,
        "alignment_score": alignment_score,
        "branch_allocation": {
            "active_pillar_cap": goal_map.ACTIVE_PILLAR_CAP,
            "active_count": len(active_pillars),
            "maintenance_count": len(maintenance_pillars),
            "archived_count": len(archived_pillars),
            "over_cap": over_cap,
            "active_pillars": active_pillars,
            "maintenance_pillars": maintenance_pillars,
            "archived_pillars": archived_pillars,
            "overallocated_pillars": overallocated_pillars,
            "capacity_warnings": capacity_warnings,
        },
        "indicator_audit": {
            "wired_lagging_count": wired_lagging_count,
            "unwired_lagging_count": len(unwired_lagging_milestones),
            "leading_milestone_count": leading_milestone_count,
            "unwired_lagging_milestones": unwired_lagging_milestones,
        },
        "orphan_work": {
            "open_todos_count": open_todos_count,
            "linked_todos_count": linked_todos_count,
            "orphan_count": orphan_count,
            "orphan_ratio_pct": orphan_ratio_pct,
            "orphan_todos": orphan_todos,
            "latest_weekly_sweep": latest_sweep,
        },
        "trade_off_history": visible_tradeoffs,
        "computed_at": utc_now_iso(),
    }


def run_weekly_orphan_sweep_for_household(
    household_id: str,
    *,
    ctx: AuthContext | None = None,
    scope: Literal["solo", "household"] = "household",
) -> dict[str, Any]:
    """Scan open Second Brain todos for unlinked orphan work and persist summary."""
    pk = f"HH#{household_id}"
    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    raw_brain = query_prefix(pk, "BRAIN#")

    if ctx is not None:
        visible_nodes = goal_map._visible_nodes(raw_nodes, ctx, scope=scope)
        visible_brain = brain._visible_items(raw_brain, ctx, scope=scope)
    else:
        visible_nodes = raw_nodes
        visible_brain = raw_brain

    active_nodes = [n for n in visible_nodes if str(n.get("status") or "active") != "archived"]
    open_todos = sorted(
        [i for i in visible_brain if i.get("type") == "todo" and i.get("status") == "open"],
        key=brain._todo_sort_key,
    )
    todo_to_nodes, _ = _collect_todo_links(active_nodes, open_todos)
    orphans = [t for t in open_todos if not todo_to_nodes.get(str(t["id"]))]

    open_count = len(open_todos)
    orphan_count = len(orphans)
    ratio = round((orphan_count / open_count) * 100.0, 1) if open_count > 0 else 0.0
    now = utc_now_iso()

    summary: dict[str, Any] = {
        "pk": pk,
        "sk": "GOALMAP#SWEEP#LATEST",
        "swept_at": now,
        "open_todos_count": open_count,
        "linked_todos_count": open_count - orphan_count,
        "orphan_count": orphan_count,
        "orphan_ratio_pct": ratio,
        "orphan_ids": [str(t["id"]) for t in orphans[:50]],
        "orphan_preview": [
            {
                "id": str(t["id"]),
                "title": str(t.get("title") or ""),
                "date": t.get("date"),
            }
            for t in orphans[:10]
        ],
    }
    return put_item(summary)


@router.get("/goal-map/alignment-audit")
def get_alignment_audit(
    scope: Literal["solo", "household"] = "household",
    currency: CurrencyCode = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Return HBR strategic alignment audit: branch states, unwired lagging goals, orphan todos."""
    return compute_alignment_audit(ctx=ctx, scope=scope, currency=currency)


@router.post("/goal-map/orphans/sweep")
def trigger_orphan_sweep(
    scope: Literal["solo", "household"] = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Run an on-demand Orphan Work Detection sweep and persist GOALMAP#SWEEP#LATEST."""
    return run_weekly_orphan_sweep_for_household(ctx.household_id, ctx=ctx, scope=scope)


@router.post("/goal-map/orphans/{brain_item_id}/resolve")
def resolve_orphan_todo(
    brain_item_id: str,
    payload: OrphanResolveRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Resolve an orphan Second Brain todo: link to a goal node, defer, or archive/prune."""
    pk = f"HH#{ctx.household_id}"
    todo = get_item(pk, f"BRAIN#{brain_item_id}")
    if not todo or not brain._can_access_item(todo, ctx):
        raise HTTPException(status_code=404, detail="Second Brain todo not found")
    if str(todo.get("type") or "") != "todo":
        raise HTTPException(status_code=400, detail="Orphan resolution only supports todo items")

    now = utc_now_iso()
    updated = dict(todo)
    meta = dict(updated.get("metadata") or {})
    linked_node_id: str | None = None

    if payload.action == "link":
        target_id = str(payload.goal_node_id or "").strip()
        node = get_item(pk, f"GOALMAP#NODE#{target_id}")
        if (
            not node
            or not goal_map._can_access_node(node, ctx)
            or str(node.get("status") or "active") == "archived"
        ):
            raise HTTPException(status_code=404, detail="Target Goal Mind Map node not found")
        meta["goal_node_id"] = target_id
        meta["goal_node_title"] = str(node.get("title") or "")
        linked_node_id = target_id
        updated["metadata"] = brain._normalize_metadata("todo", meta)
    elif payload.action == "defer":
        today = datetime.now(UTC).date()
        if payload.defer_until:
            next_due = payload.defer_until
        else:
            try:
                existing_dt = date.fromisoformat(str(updated.get("date") or "")[:10])
            except ValueError:
                existing_dt = today
            anchor = max(today, existing_dt)
            next_due = (anchor + timedelta(days=payload.defer_days)).isoformat()
        updated["date"] = next_due
        meta["deferral_count"] = int(meta.get("deferral_count") or 0) + 1
        meta["last_deferred_at"] = now
        updated["metadata"] = brain._normalize_metadata("todo", meta)
    elif payload.action == "archive":
        updated["status"] = "archived"

    updated["updated_at"] = now
    saved = put_item(updated)
    return {
        "status": "resolved",
        "action": payload.action,
        "goal_node_id": linked_node_id,
        "item": saved,
    }


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


@router.post("/goal-map/reviews/generate")
def generate_executive_review(
    payload: ExecutiveReviewGenerateRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Synthesize a Quarterly Double-Loop Executive Review memo from Arca telemetry."""
    pk = f"HH#{ctx.household_id}"
    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat()
    today_iso = now_dt.strftime("%Y-%m-%d")
    quarter = payload.quarter or _current_quarter(now_dt)

    audit = compute_alignment_audit(ctx=ctx, scope=payload.scope, currency=payload.currency)
    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    graph = goal_map._resolve_graph(
        raw_nodes=raw_nodes,
        ctx=ctx,
        scope=payload.scope,
        currency=payload.currency,
        lens="alignment",
        include_archived=False,
    )
    nodes_by_id = {str(n["id"]): n for n in graph["nodes"]}

    focus_tel = focus._compute_telemetry_for_scope(
        pk=pk,
        ctx=ctx,
        scope=payload.scope,
        days=90,
        target_date=today_iso,
    )
    raw_brain = query_prefix(pk, "BRAIN#")
    visible_brain = brain._visible_items(raw_brain, ctx, scope=payload.scope)
    workout_stats = brain.compute_workout_stats(visible_brain)

    stagnant_cutoff = now_dt - timedelta(days=payload.stagnant_days)
    unwired_ids = {
        str(m["id"]) for m in audit["indicator_audit"]["unwired_lagging_milestones"]
    }

    flagged_milestones: list[dict[str, Any]] = []
    for node in graph["nodes"]:
        if str(node.get("tier") or "") != "milestone":
            continue
        status = str(node.get("status") or "active")
        if status == "completed":
            continue
        nid = str(node["id"])
        reasons: list[str] = []
        deferrals = int(node.get("deferral_count") or 0)
        due = str(node.get("due_date") or "")[:10] or None
        pct = (node.get("telemetry") or {}).get("progress_pct")
        last_prog_dt = _parse_iso_dt(
            node.get("last_progress_at") or node.get("updated_at") or node.get("created_at")
        )

        if deferrals >= 2:
            reasons.append(f"deferred {deferrals} times")
        if status == "paused":
            reasons.append("currently paused")
        if due and due < today_iso:
            reasons.append(f"past target date ({due})")
        if (
            pct is not None
            and float(pct) < 35.0
            and last_prog_dt is not None
            and last_prog_dt < stagnant_cutoff
        ):
            reasons.append(f"stagnant at {pct:.0f}% for >{payload.stagnant_days}d")
        if nid in unwired_ids:
            reasons.append("unwired lagging outcome (no leading leaf)")

        if reasons:
            pillar = _ancestor_pillar(node, nodes_by_id)
            flagged_milestones.append(
                {
                    "id": nid,
                    "title": str(node.get("title") or ""),
                    "pillar_title": str(pillar.get("title") or "") if pillar else None,
                    "status": status,
                    "health": node.get("health", "neutral"),
                    "progress_pct": pct,
                    "due_date": due,
                    "deferral_count": deferrals,
                    "reasons": reasons,
                }
            )

    overdue_cutoff = (now_dt.date() - timedelta(days=14)).isoformat()
    flagged_todos: list[dict[str, Any]] = []
    for todo in visible_brain:
        if todo.get("type") != "todo" or todo.get("status") != "open":
            continue
        meta = todo.get("metadata") if isinstance(todo.get("metadata"), dict) else {}
        def_cnt = int(meta.get("deferral_count") or 0) if isinstance(meta, dict) else 0
        due = str(todo.get("date") or "")[:10] or None
        reasons = []
        if def_cnt >= 2:
            reasons.append(f"deferred {def_cnt} times")
        if due and due <= overdue_cutoff:
            reasons.append(f"overdue since {due}")
        if reasons:
            flagged_todos.append(
                {
                    "id": str(todo["id"]),
                    "title": str(todo.get("title") or ""),
                    "date": due,
                    "deferral_count": def_cnt,
                    "reasons": reasons,
                }
            )

    branch_alloc = audit["branch_allocation"]
    overallocated_pillars = list(branch_alloc["overallocated_pillars"])
    orphan_work = audit["orphan_work"]
    unwired_list = audit["indicator_audit"]["unwired_lagging_milestones"]
    override_count = sum(
        1 for t in audit["trade_off_history"] if str(t.get("action") or "") == "explicit_override"
    )

    # Double-Loop Strategic Questions (Argyris framework: challenge the targets themselves)
    questions: list[str] = []
    if flagged_milestones:
        top_ms = ", ".join(f"'{m['title']}'" for m in flagged_milestones[:3])
        questions.append(
            f"Is {top_ms} still the right target? Repeated deferrals or stagnation often signal "
            "a goal you outgrew rather than a discipline failure."
        )
    if branch_alloc["over_cap"] or overallocated_pillars:
        candidates = (
            [p["title"] for p in overallocated_pillars[:3]]
            if overallocated_pillars
            else [p["title"] for p in branch_alloc["active_pillars"][:4]]
        )
        questions.append(
            f"Capacity is fixed ({branch_alloc['active_count']}/{branch_alloc['active_pillar_cap']}"
            f" active pillars). Which branch ({', '.join(candidates)}) should move to maintenance "
            "mode next quarter to protect compounding focus?"
        )
    if unwired_list:
        ms_titles = ", ".join(f"'{m['title']}'" for m in unwired_list[:3])
        questions.append(
            f"Lagging outcomes {ms_titles} lack controllable leading habits. What weekly input "
            "will you wire beneath each—or should the target be pruned?"
        )
    if orphan_work["orphan_count"] > 0:
        questions.append(
            f"{orphan_work['orphan_count']} open todos ({orphan_work['orphan_ratio_pct']}% of open "
            "work) are unlinked to any Goal Mind Map branch. Which represent unaligned busywork "
            "that should be archived or delegated?"
        )
    if flagged_todos:
        t_titles = ", ".join(f"'{t['title']}'" for t in flagged_todos[:3])
        questions.append(
            f"Open todos {t_titles} have been repeatedly deferred or overdue. Should you delete "
            "them outright instead of carrying zombie commitments?"
        )
    if not questions:
        questions.append(
            f"Your system is highly aligned ({audit['alignment_score']}/100). Are your current "
            "active pillars still ambitious enough for your 3-year North Star, or should one move "
            "to maintenance to fund a higher-leverage bet?"
        )

    focus_summary = focus_tel["summary"]
    metrics: dict[str, Any] = {
        "overall_progress_pct": graph["summary"]["overall_progress_pct"],
        "alignment_score": audit["alignment_score"],
        "active_pillar_count": branch_alloc["active_count"],
        "active_pillar_cap": branch_alloc["active_pillar_cap"],
        "maintenance_pillar_count": branch_alloc["maintenance_count"],
        "overallocated_pillar_count": len(overallocated_pillars),
        "porter_overrides_count": override_count,
        "unwired_lagging_count": len(unwired_list),
        "orphan_todo_count": orphan_work["orphan_count"],
        "orphan_ratio_pct": orphan_work["orphan_ratio_pct"],
        "flagged_milestones_count": len(flagged_milestones),
        "flagged_todos_count": len(flagged_todos),
        "focus_sprints_90d": focus_summary["completed_sprints"],
        "focus_hours_90d": round(focus_summary["total_focus_minutes"] / 60.0, 1),
        "workouts_30d": workout_stats["workouts_30d"],
    }

    # Build concise executive memo in Markdown
    memo_lines = [
        f"# {quarter} Quarterly Double-Loop Executive Review",
        "",
        f"**Scope:** {payload.scope.title()} | **Alignment Score:** {audit['alignment_score']}/100 "
        f"| **Overall Progress:** {metrics['overall_progress_pct']}%",
        "",
        "## 1. Focus Load & Strategic Allocation",
        (
            f"- **Primary Branches:** {branch_alloc['active_count']}/"
            f"{branch_alloc['active_pillar_cap']} active, "
            f"{branch_alloc['maintenance_count']} maintenance, "
            f"{branch_alloc['archived_count']} archived"
            + (" *(OVER CAP)*" if branch_alloc["over_cap"] else "")
        ),
        (
            f"- **Execution Cadence (90d):** {metrics['focus_sprints_90d']} completed ultradian "
            f"sprints ({metrics['focus_hours_90d']}h deep focus) · {metrics['workouts_30d']} "
            "workouts (30d)"
        ),
        (
            f"- **Leading/Lagging Coverage:** {audit['indicator_audit']['wired_lagging_count']} "
            f"wired lagging goals, {metrics['unwired_lagging_count']} unwired"
        ),
        (
            f"- **Orphan Work:** {orphan_work['orphan_count']}/{orphan_work['open_todos_count']} "
            f"open todos unlinked ({orphan_work['orphan_ratio_pct']}%)"
        ),
        "",
        "## 2. Strategic Drift & Flagged Commitments",
    ]
    if flagged_milestones:
        for fm in flagged_milestones[:10]:
            memo_lines.append(
                f"- **Milestone:** {fm['title']} — {', '.join(fm['reasons'])}"
            )
    else:
        memo_lines.append("- No stagnant or repeatedly deferred milestones flagged.")

    if flagged_todos:
        for ft in flagged_todos[:8]:
            memo_lines.append(f"- **Todo:** {ft['title']} — {', '.join(ft['reasons'])}")

    if branch_alloc["capacity_warnings"]:
        memo_lines.append("")
        memo_lines.append("## 3. Capacity Warnings")
        for warn in branch_alloc["capacity_warnings"]:
            memo_lines.append(f"- {warn}")

    memo_lines.append("")
    memo_lines.append("## Double-Loop Reflection Questions")
    for idx, q_text in enumerate(questions, start=1):
        memo_lines.append(f"{idx}. {q_text}")

    markdown_memo = "\n".join(memo_lines)

    review_id = f"rev_{uuid.uuid4().hex[:8]}"
    brain_item_id: str | None = None
    if payload.save_to_brain:
        saved_note = brain.upsert_brain_item(
            payload=BrainItemUpsert(
                type="note",
                title=f"{quarter} Quarterly Double-Loop Executive Review",
                content=markdown_memo,
                date=today_iso,
                pinned=False,
                tags=["executive-review", "hbr-strategy", quarter.lower()],
                search_keywords=[
                    "executive",
                    "review",
                    "quarterly",
                    "double-loop",
                    "strategy",
                    "alignment",
                    quarter.lower(),
                ],
                visibility=payload.scope,
                source="web",
                metadata={
                    "knowledge_layer": "distilled",
                    "review_id": review_id,
                    "quarter": quarter,
                    "alignment_score": audit["alignment_score"],
                },
            ),
            ctx=ctx,
        )
        brain_item_id = str(saved_note["id"])

    record: dict[str, Any] = {
        "pk": pk,
        "sk": f"GOALMAP#REVIEW#{quarter}#{review_id}",
        "id": review_id,
        "owner_id": ctx.user_id,
        "visibility": payload.scope,
        "quarter": quarter,
        "scope": payload.scope,
        "currency": payload.currency,
        "alignment_score": audit["alignment_score"],
        "metrics": metrics,
        "flagged_milestones": flagged_milestones,
        "flagged_todos": flagged_todos,
        "overallocated_pillars": overallocated_pillars,
        "capacity_warnings": branch_alloc["capacity_warnings"],
        "double_loop_questions": questions,
        "markdown_memo": markdown_memo,
        "brain_item_id": brain_item_id,
        "created_at": now_iso,
    }
    return put_item(record)


@router.get("/goal-map/reviews")
def list_executive_reviews(
    scope: Literal["solo", "household"] = "household",
    limit: int = Query(default=12, ge=1, le=50),
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """List saved Quarterly Double-Loop Executive Reviews newest first."""
    pk = f"HH#{ctx.household_id}"
    raw = query_prefix(pk, "GOALMAP#REVIEW#", scan_index_forward=False)
    visible = _visible_scoped_records(raw, ctx, scope, owner_field="owner_id")
    visible.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return {"count": len(visible), "items": visible[:limit]}
