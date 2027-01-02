"""Unified Second Brain module: memories, todos, workouts, and notes.

Stores all entries in Arca's existing single-table DynamoDB under `pk = HH#{household_id}`,
`sk = BRAIN#{id}` with solo/household visibility, per-type metadata normalization,
deterministic workout streak/PR analytics, and pure-Python BM25 + keyword search.
"""

from __future__ import annotations

import calendar
import math
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    BrainItemPatch,
    BrainItemUpsert,
    BrainSynthesisCommitRequest,
    utc_now_iso,
)
from app.services.media import attach_presigned_urls, delete_media_object

router = APIRouter(prefix="/api/v1", tags=["brain"])

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
_VALID_WORKOUT_TYPES = {"strength", "run", "cardio", "mobility", "sport", "other"}
_VALID_PRIORITIES = {"low", "medium", "high"}
_VALID_RECURRENCES = {"", "daily", "weekly", "monthly"}


def _clean_str_list(values: list[str] | None, *, limit: int = 24) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        val = str(raw).strip().lower()
        if not val or val in seen:
            continue
        seen.add(val)
        cleaned.append(val[:60])
        if len(cleaned) >= limit:
            break
    return cleaned


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    match = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(match.group(0)) if match else None


def _safe_int(val: Any) -> int | None:
    num = _safe_float(val)
    return int(round(num)) if num is not None else None


def _normalize_exercise(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str):
        name = raw.strip()
        return {"name": name} if name else None
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or raw.get("exercise") or raw.get("title") or "").strip()
    if not name:
        return None
    out: dict[str, Any] = {"name": name[:120]}
    sets = _safe_int(raw.get("sets"))
    reps = _safe_int(raw.get("reps"))
    weight_kg = _safe_float(raw.get("weight_kg", raw.get("weight")))
    distance_km = _safe_float(raw.get("distance_km", raw.get("distance")))
    duration_sec = _safe_int(raw.get("duration_sec", raw.get("duration")))
    notes = str(raw.get("notes") or "").strip()
    if sets is not None and sets > 0:
        out["sets"] = sets
    if reps is not None and reps > 0:
        out["reps"] = reps
    if weight_kg is not None and weight_kg >= 0:
        out["weight_kg"] = round(weight_kg, 2)
    if distance_km is not None and distance_km > 0:
        out["distance_km"] = round(distance_km, 2)
    if duration_sec is not None and duration_sec > 0:
        out["duration_sec"] = duration_sec
    if notes:
        out["notes"] = notes[:240]
    return out


def _normalize_metadata(item_type: str, metadata: dict[str, Any] | None) -> dict[str, Any]:
    meta = dict(metadata or {})
    if item_type == "todo":
        prio = str(meta.get("priority") or "medium").strip().lower()
        meta["priority"] = prio if prio in _VALID_PRIORITIES else "medium"
        rec = str(meta.get("recurrence") or "").strip().lower()
        if rec in _VALID_RECURRENCES and rec:
            meta["recurrence"] = rec
        else:
            meta.pop("recurrence", None)
        goal_node_id = str(meta.get("goal_node_id") or "").strip()
        if goal_node_id:
            meta["goal_node_id"] = goal_node_id[:64]
            goal_node_title = str(meta.get("goal_node_title") or "").strip()
            if goal_node_title:
                meta["goal_node_title"] = goal_node_title[:160]
            else:
                meta.pop("goal_node_title", None)
        else:
            meta.pop("goal_node_id", None)
            meta.pop("goal_node_title", None)
        def_cnt = _safe_int(meta.get("deferral_count"))
        if def_cnt is not None and def_cnt > 0:
            meta["deferral_count"] = def_cnt
        else:
            meta.pop("deferral_count", None)
        last_def = str(meta.get("last_deferred_at") or "").strip()
        if last_def:
            meta["last_deferred_at"] = last_def[:64]
        else:
            meta.pop("last_deferred_at", None)
        return meta

    if item_type == "workout":
        wtype = str(meta.get("workout_type") or "strength").strip().lower()
        meta["workout_type"] = wtype if wtype in _VALID_WORKOUT_TYPES else "other"
        dur = _safe_int(meta.get("duration_min", meta.get("duration")))
        if dur is not None and dur > 0:
            meta["duration_min"] = dur
        else:
            meta.pop("duration_min", None)
        rpe = _safe_int(meta.get("rpe"))
        if rpe is not None:
            meta["rpe"] = max(1, min(10, rpe))
        else:
            meta.pop("rpe", None)
        cals = _safe_int(meta.get("calories"))
        if cals is not None and cals > 0:
            meta["calories"] = cals
        else:
            meta.pop("calories", None)
        raw_ex = meta.get("exercises") or meta.get("lifts") or []
        if isinstance(raw_ex, list):
            normalized_ex = [ex for ex in (_normalize_exercise(e) for e in raw_ex) if ex]
            if normalized_ex:
                meta["exercises"] = normalized_ex
            else:
                meta.pop("exercises", None)
        meta.pop("lifts", None)
        return meta

    return meta


def _default_status(item_type: str) -> str:
    return "open" if item_type == "todo" else "active"


def _next_recurrence_date(base_date_str: str | None, recurrence: str) -> str:
    """Compute the next YYYY-MM-DD occurrence for a completed recurring todo."""
    today = datetime.now(UTC).date()
    try:
        base = date.fromisoformat(str(base_date_str or "")[:10])
    except ValueError:
        base = today
    anchor = max(base, today)
    if recurrence == "daily":
        return (anchor + timedelta(days=1)).isoformat()
    if recurrence == "weekly":
        return (anchor + timedelta(days=7)).isoformat()
    if recurrence == "monthly":
        year = anchor.year + (1 if anchor.month == 12 else 0)
        month = 1 if anchor.month == 12 else anchor.month + 1
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(anchor.day, last_day)).isoformat()
    return (anchor + timedelta(days=1)).isoformat()


def _spawn_recurring_todo(
    completed_item: dict[str, Any],
    ctx: AuthContext,
    now_iso: str,
) -> dict[str, Any] | None:
    if completed_item.get("type") != "todo":
        return None
    raw_meta = completed_item.get("metadata")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    recurrence = str(meta.get("recurrence") or "").strip().lower()
    if recurrence not in {"daily", "weekly", "monthly"}:
        return None
    next_id = f"br_{uuid.uuid4().hex[:10]}"
    next_date = _next_recurrence_date(completed_item.get("date"), recurrence)
    next_item: dict[str, Any] = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"BRAIN#{next_id}",
        "id": next_id,
        "owner_id": str(completed_item.get("owner_id") or ctx.user_id),
        "type": "todo",
        "title": str(completed_item.get("title") or "").strip(),
        "content": str(completed_item.get("content") or "").strip(),
        "status": "open",
        "date": next_date,
        "pinned": False,
        "tags": list(completed_item.get("tags") or []),
        "search_keywords": list(completed_item.get("search_keywords") or []),
        "visibility": str(completed_item.get("visibility") or "solo"),
        "source": str(completed_item.get("source") or "web"),
        "metadata": dict(meta),
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    return put_item(next_item)


def _visible_items(
    items: list[dict[str, Any]],
    ctx: AuthContext,
    scope: str = "household",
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


def _can_access_item(item: dict[str, Any], ctx: AuthContext) -> bool:
    vis = str(item.get("visibility") or "solo")
    if vis == "solo":
        return str(item.get("owner_id") or "") == ctx.user_id
    return True


def _stem_token(tok: str) -> str:
    if len(tok) <= 3:
        return tok
    for suffix in ("ings", "ing", "ied", "ies", "ed", "es", "s"):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 3:
            return tok[: -len(suffix)]
    return tok


def _tokenize(text: str) -> list[str]:
    return [_stem_token(t) for t in _TOKEN_RE.findall(text.lower())]


def _extract_item_fields(item: dict[str, Any]) -> dict[str, list[str]]:
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    ex_names: list[str] = []
    if isinstance(meta, dict) and isinstance(meta.get("exercises"), list):
        for ex in meta["exercises"]:
            if isinstance(ex, dict) and ex.get("name"):
                ex_names.append(str(ex["name"]))
                if ex.get("notes"):
                    ex_names.append(str(ex["notes"]))
    return {
        "title": _tokenize(str(item.get("title") or "")),
        "tags": _tokenize(" ".join(str(t) for t in (item.get("tags") or []))),
        "keywords": _tokenize(" ".join(str(k) for k in (item.get("search_keywords") or []))),
        "exercises": _tokenize(" ".join(ex_names)),
        "content": _tokenize(str(item.get("content") or "")),
    }


def _rank_items(items: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    q_clean = query.strip().lower()
    q_tokens = _tokenize(q_clean)
    if not q_tokens:
        return items

    field_weights = {
        "title": 3.2,
        "tags": 2.6,
        "keywords": 2.2,
        "exercises": 2.2,
        "content": 1.0,
    }

    tokenized_docs = [_extract_item_fields(it) for it in items]
    n_docs = max(len(items), 1)

    # Document frequency across all fields for IDF
    df: dict[str, int] = {}
    for doc in tokenized_docs:
        unique_toks = set().union(*doc.values())
        for qt in set(q_tokens):
            if any(dt == qt or dt.startswith(qt) for dt in unique_toks):
                df[qt] = df.get(qt, 0) + 1

    scored: list[tuple[float, dict[str, Any]]] = []
    for item, doc in zip(items, tokenized_docs, strict=True):
        score = 0.0
        matched_q_terms = 0
        for qt in set(q_tokens):
            idf = math.log(1.0 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
            term_hit = False
            for field, weight in field_weights.items():
                ftoks = doc[field]
                if not ftoks:
                    continue
                exact_tf = sum(1 for t in ftoks if t == qt)
                prefix_tf = sum(1 for t in ftoks if t != qt and t.startswith(qt))
                tf = exact_tf + 0.65 * prefix_tf
                if tf > 0:
                    term_hit = True
                    # BM25-style saturating term frequency
                    norm_tf = (tf * 2.2) / (tf + 1.2 * (0.5 + 0.5 * (len(ftoks) / 12.0)))
                    score += weight * idf * norm_tf
            if term_hit:
                matched_q_terms += 1

        if score <= 0:
            continue

        # Exact substring boost on title/content/tags
        haystack = " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("content") or ""),
                " ".join(str(t) for t in (item.get("tags") or [])),
                " ".join(str(k) for k in (item.get("search_keywords") or [])),
            ]
        ).lower()
        if len(q_clean) >= 3 and q_clean in haystack:
            score += 2.5

        # Multi-term coverage bonus
        coverage = matched_q_terms / max(len(set(q_tokens)), 1)
        score *= 0.75 + 0.5 * coverage

        if item.get("pinned"):
            score += 0.6

        scored.append((round(score, 4), item))

    scored.sort(
        key=lambda pair: (
            pair[0],
            str(pair[1].get("date") or ""),
            str(pair[1].get("updated_at") or ""),
        ),
        reverse=True,
    )
    return [{**it, "_score": sc} for sc, it in scored]


def compute_workout_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    workouts = [
        i
        for i in items
        if i.get("type") == "workout" and str(i.get("status") or "active") != "archived"
    ]
    if not workouts:
        return {
            "total_workouts": 0,
            "workouts_7d": 0,
            "workouts_30d": 0,
            "current_streak_days": 0,
            "best_streak_days": 0,
            "exercise_prs": [],
        }

    today = datetime.now(UTC).date()
    cut_7 = (today - timedelta(days=6)).isoformat()
    cut_30 = (today - timedelta(days=29)).isoformat()

    workout_dates: set[date] = set()
    workouts_7d = 0
    workouts_30d = 0
    prs: dict[str, dict[str, Any]] = {}

    for w in workouts:
        d_str = str(w.get("date") or "")[:10]
        if d_str >= cut_7:
            workouts_7d += 1
        if d_str >= cut_30:
            workouts_30d += 1
        try:
            workout_dates.add(date.fromisoformat(d_str))
        except ValueError:
            pass

        meta = w.get("metadata") if isinstance(w.get("metadata"), dict) else {}
        exercises = meta.get("exercises") if isinstance(meta, dict) else []
        if not isinstance(exercises, list):
            continue
        for ex in exercises:
            if not isinstance(ex, dict) or not ex.get("name"):
                continue
            raw_name = str(ex["name"]).strip()
            key = raw_name.lower()
            weight = _safe_float(ex.get("weight_kg"))
            reps = _safe_int(ex.get("reps"))
            sets = _safe_int(ex.get("sets"))
            dist = _safe_float(ex.get("distance_km"))

            rec = prs.get(key)
            if not rec:
                prs[key] = {
                    "exercise": raw_name,
                    "max_weight_kg": weight,
                    "best_reps": reps,
                    "best_sets": sets,
                    "max_distance_km": dist,
                    "sessions": 1,
                    "last_date": d_str,
                }
            else:
                rec["sessions"] += 1
                if d_str > str(rec.get("last_date") or ""):
                    rec["last_date"] = d_str
                if weight is not None and (
                    rec["max_weight_kg"] is None or weight > rec["max_weight_kg"]
                ):
                    rec["max_weight_kg"] = weight
                    rec["best_reps"] = reps
                    rec["best_sets"] = sets
                if dist is not None and (
                    rec["max_distance_km"] is None or dist > rec["max_distance_km"]
                ):
                    rec["max_distance_km"] = dist

    # Compute current and best consecutive-day streaks
    sorted_days = sorted(workout_dates)
    best_streak = 0
    run_len = 0
    prev_day: date | None = None
    for d in sorted_days:
        if prev_day is not None and (d - prev_day).days == 1:
            run_len += 1
        else:
            run_len = 1
        if run_len > best_streak:
            best_streak = run_len
        prev_day = d

    current_streak = 0
    cursor = today if today in workout_dates else today - timedelta(days=1)
    while cursor in workout_dates:
        current_streak += 1
        cursor -= timedelta(days=1)

    top_prs = sorted(
        prs.values(),
        key=lambda r: (r["sessions"], str(r.get("last_date") or "")),
        reverse=True,
    )[:12]

    return {
        "total_workouts": len(workouts),
        "workouts_7d": workouts_7d,
        "workouts_30d": workouts_30d,
        "current_streak_days": current_streak,
        "best_streak_days": best_streak,
        "exercise_prs": top_prs,
    }


def _todo_sort_key(item: dict[str, Any]) -> tuple[str, int, str]:
    due = str(item.get("date") or "9999-12-31")
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    prio = str(meta.get("priority") or "medium").lower()
    return (due, _PRIORITY_RANK.get(prio, 1), str(item.get("updated_at") or ""))


def _default_sort_key(item: dict[str, Any]) -> tuple[int, str, str]:
    return (
        1 if item.get("pinned") else 0,
        str(item.get("date") or ""),
        str(item.get("updated_at") or ""),
    )


@router.get("/brain/briefing")
def get_brain_briefing(
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Single-call Second Brain context briefing for Gemini & Arca PWA."""
    all_raw = query_prefix(f"HH#{ctx.household_id}", "BRAIN#")
    items = _visible_items(all_raw, ctx, scope=scope)
    active_items = [i for i in items if str(i.get("status") or "active") != "archived"]

    pinned_memories = sorted(
        [i for i in active_items if i.get("pinned")],
        key=lambda x: str(x.get("updated_at") or ""),
        reverse=True,
    )[:20]

    open_todos = sorted(
        [i for i in active_items if i.get("type") == "todo" and i.get("status") == "open"],
        key=_todo_sort_key,
    )

    recent_workouts = sorted(
        [i for i in active_items if i.get("type") == "workout"],
        key=lambda x: (str(x.get("date") or ""), str(x.get("updated_at") or "")),
        reverse=True,
    )[:10]

    workout_stats = compute_workout_stats(active_items)

    tag_counts: dict[str, int] = {}
    counts_by_type: dict[str, int] = {"memory": 0, "todo": 0, "workout": 0, "note": 0}
    for it in active_items:
        t = str(it.get("type") or "note")
        counts_by_type[t] = counts_by_type.get(t, 0) + 1
        for tag in it.get("tags") or []:
            ts = str(tag)
            tag_counts[ts] = tag_counts.get(ts, 0) + 1

    top_tags = [k for k, _ in sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)[:25]]
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    overdue_todos = sum(
        1 for t in open_todos if t.get("date") and str(t["date"])[:10] < today_iso
    )
    due_today_todos = sum(
        1 for t in open_todos if t.get("date") and str(t["date"])[:10] == today_iso
    )

    from app.modules import documents as documents_mod

    documents_expiring = documents_mod.get_expiring_briefing_summary(ctx, days=90)

    return {
        "scope": scope,
        "today": today_iso,
        "counts": {
            **counts_by_type,
            "open_todos": len(open_todos),
            "overdue_todos": overdue_todos,
            "due_today_todos": due_today_todos,
            "pinned": len(pinned_memories),
            "total_active": len(active_items),
            "expiring_documents": documents_expiring["count"],
        },
        "pinned_memories": attach_presigned_urls(pinned_memories),
        "open_todos": attach_presigned_urls(open_todos[:25]),
        "recent_workouts": attach_presigned_urls(recent_workouts),
        "workout_stats": workout_stats,
        "all_tags": top_tags,
        "documents_expiring": documents_expiring,
    }


@router.get("/brain/items")
def search_brain_items(
    q: str = "",
    type: str | None = None,
    status: str | None = None,
    tags: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    pinned: bool | None = None,
    include_archived: bool = False,
    scope: str = "household",
    limit: int = 50,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Unified ranked search and structured filter across all Second Brain items."""
    all_raw = query_prefix(f"HH#{ctx.household_id}", "BRAIN#")
    visible = _visible_items(all_raw, ctx, scope=scope)

    filtered: list[dict[str, Any]] = []
    req_tags = (
        {t.strip().lower() for t in tags.split(",") if t.strip()} if tags else set()
    )
    for it in visible:
        st = str(it.get("status") or _default_status(str(it.get("type") or "note")))
        if not include_archived and status != "archived" and st == "archived":
            continue
        if type and str(it.get("type") or "") != type:
            continue
        if status and st != status:
            continue
        if pinned is not None and bool(it.get("pinned", False)) != pinned:
            continue
        if req_tags:
            item_tags = {str(t).lower() for t in (it.get("tags") or [])}
            if not req_tags.issubset(item_tags):
                continue
        item_date = str(it.get("date") or "")[:10]
        if date_from and (not item_date or item_date < date_from):
            continue
        if date_to and (not item_date or item_date > date_to):
            continue
        filtered.append(it)

    if q.strip():
        ranked = _rank_items(filtered, q)
    elif type == "todo" and status == "open":
        ranked = sorted(filtered, key=_todo_sort_key)
    else:
        ranked = sorted(filtered, key=_default_sort_key, reverse=True)

    capped_limit = max(1, min(limit, 200))
    resp: dict[str, Any] = {
        "count": len(ranked),
        "items": attach_presigned_urls(ranked[:capped_limit]),
    }
    if type == "workout":
        resp["workout_stats"] = compute_workout_stats(visible)
    return resp


@router.post("/brain/items")
def upsert_brain_item(
    payload: BrainItemUpsert,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Create a new Second Brain item or update an existing one when `id` is supplied."""
    now = utc_now_iso()
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")

    if payload.id:
        existing = get_item(f"HH#{ctx.household_id}", f"BRAIN#{payload.id}")
        if not existing or not _can_access_item(existing, ctx):
            raise HTTPException(status_code=404, detail="Brain item not found")
        item_type = payload.type
        status = payload.status or str(existing.get("status") or _default_status(item_type))
        merged_meta = dict(existing.get("metadata") or {})
        merged_meta.update(payload.metadata or {})
        item: dict[str, Any] = {
            **existing,
            "type": item_type,
            "title": payload.title.strip(),
            "content": payload.content.strip(),
            "status": status,
            "date": payload.date if payload.date is not None else existing.get("date"),
            "pinned": payload.pinned,
            "tags": _clean_str_list(payload.tags),
            "search_keywords": _clean_str_list(payload.search_keywords),
            "visibility": payload.visibility,
            "metadata": _normalize_metadata(item_type, merged_meta),
            "updated_at": now,
        }
        if status == "done" and not item.get("completed_at"):
            item["completed_at"] = now
        elif status != "done":
            item.pop("completed_at", None)
        return put_item(item)

    item_id = f"br_{uuid.uuid4().hex[:10]}"
    status = payload.status or _default_status(payload.type)
    item_date = payload.date
    if not item_date and payload.type == "workout":
        item_date = today_iso

    item = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"BRAIN#{item_id}",
        "id": item_id,
        "owner_id": ctx.user_id,
        "type": payload.type,
        "title": payload.title.strip(),
        "content": payload.content.strip(),
        "status": status,
        "date": item_date,
        "pinned": payload.pinned,
        "tags": _clean_str_list(payload.tags),
        "search_keywords": _clean_str_list(payload.search_keywords),
        "visibility": payload.visibility,
        "source": payload.source,
        "metadata": _normalize_metadata(payload.type, dict(payload.metadata or {})),
        "created_at": now,
        "updated_at": now,
    }
    if status == "done":
        item["completed_at"] = now
    return put_item(item)


@router.patch("/brain/items/{item_id}")
def patch_brain_item(
    item_id: str,
    payload: BrainItemPatch,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Partially update an existing Second Brain item (toggle todo, pin, edit metadata)."""
    existing = get_item(f"HH#{ctx.household_id}", f"BRAIN#{item_id}")
    if not existing or not _can_access_item(existing, ctx):
        raise HTTPException(status_code=404, detail="Brain item not found")

    now = utc_now_iso()
    existing_type = str(existing.get("type") or "note")
    prev_status = str(existing.get("status") or _default_status(existing_type))
    item_type = payload.type or existing_type
    if payload.type is not None:
        existing["type"] = payload.type
    if payload.title is not None:
        existing["title"] = payload.title.strip()
    if payload.content is not None:
        existing["content"] = payload.content.strip()
    if payload.status is not None:
        existing["status"] = payload.status
        if payload.status == "done":
            existing["completed_at"] = now
        else:
            existing.pop("completed_at", None)
    if payload.date is not None:
        existing["date"] = payload.date or None
    if payload.pinned is not None:
        existing["pinned"] = payload.pinned
    if payload.tags is not None:
        existing["tags"] = _clean_str_list(payload.tags)
    if payload.search_keywords is not None:
        existing["search_keywords"] = _clean_str_list(payload.search_keywords)
    if payload.visibility is not None:
        existing["visibility"] = payload.visibility
    if payload.metadata is not None:
        merged = dict(existing.get("metadata") or {})
        merged.update(payload.metadata)
        existing["metadata"] = _normalize_metadata(item_type, merged)

    existing["updated_at"] = now
    saved = put_item(existing)
    if prev_status != "done" and saved.get("status") == "done":
        spawned = _spawn_recurring_todo(saved, ctx, now)
        if spawned:
            return {**saved, "next_occurrence": spawned}
    return saved


@router.delete("/brain/items/{item_id}")
def delete_brain_item(
    item_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    """Permanently delete a Second Brain item."""
    existing = get_item(f"HH#{ctx.household_id}", f"BRAIN#{item_id}")
    if not existing or not _can_access_item(existing, ctx):
        raise HTTPException(status_code=404, detail="Brain item not found")
    raw_meta = existing.get("metadata")
    if isinstance(raw_meta, dict) and isinstance(raw_meta.get("attachments"), list):
        # Only delete S3 objects that aren't still referenced by another Brain item (e.g. raw_ref)
        other_items = query_prefix(f"HH#{ctx.household_id}", "BRAIN#")
        referenced_keys: set[str] = set()
        for other in other_items:
            if str(other.get("id") or "") == item_id:
                continue
            om = other.get("metadata")
            if isinstance(om, dict) and isinstance(om.get("attachments"), list):
                for att in om["attachments"]:
                    if isinstance(att, dict) and att.get("s3_key"):
                        referenced_keys.add(str(att["s3_key"]))
        for att in raw_meta["attachments"]:
            if isinstance(att, dict) and att.get("s3_key"):
                key = str(att["s3_key"])
                if key not in referenced_keys:
                    delete_media_object(key)
    delete_item(str(existing["pk"]), str(existing["sk"]))
    return {"status": "deleted", "id": item_id}


# ── Two-Layer Knowledge Synthesis (Raw Captures -> Distilled Dossiers) ────────
_SYNTHESIS_PLAYBOOK = (
    "You are synthesizing the user's raw Arca inbox (WhatsApp forwards, charts, daily dumps) "
    "into high-signal, incremental Second Brain knowledge.\n"
    "1. Cluster related raw items (e.g. multiple forwards on the same stock, theme, or personal "
    "topic) into ONE crisp entry rather than keeping fragmented messages.\n"
    "2. Prefer UPDATING an existing dossier (pass its `id` from `existing_dossiers`) instead of "
    "creating duplicates — append dated insights, preserve prior valid points, and prune fluff.\n"
    "3. For investment notes/dossiers, structure content with: Core Thesis, Key Evidence/Numbers, "
    "Dated Evolution Log (cross-referencing `recent_tracker_activity` when relevant), and Open "
    "Questions / Counter-Thesis.\n"
    "4. Extract actionable reminders into `type='todo'` with `date` and `priority`.\n"
    "5. Link every distilled item back to its raw sources via `source_refs: ['br_...']` "
    "(S3 chart attachments from `source_refs` are automatically carried over).\n"
    "6. Put every synthesized raw item ID in `archive_raw_ids` (preserved as verbatim raw_ref) "
    "and pure junk/greetings ('test', etc.) in `prune_noise_ids`.\n"
    "7. Commit everything in ONE single `brain_commit_synthesis` call."
)


def _is_pending_raw(item: dict[str, Any]) -> bool:
    st = str(item.get("status") or "active")
    if st == "archived":
        return False
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    layer = str(meta.get("knowledge_layer") or "").lower()
    if layer == "raw":
        return True
    if layer in {"distilled", "raw_ref", "pruned"}:
        return False
    # Treat legacy/untagged WhatsApp captures or explicitly tagged #raw/#inbox items as pending raw
    if str(item.get("source") or "") == "whatsapp":
        return True
    tags = {str(t).lower() for t in (item.get("tags") or [])}
    return bool(tags & {"raw", "inbox"})


@router.get("/brain/synthesis-inbox")
def get_synthesis_inbox(
    include_recent_days: int = 0,
    limit: int = 50,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Fetch unsynthesized raw captures + existing distilled dossiers for Gemini synthesis."""
    all_raw = query_prefix(f"HH#{ctx.household_id}", "BRAIN#")
    visible = _visible_items(all_raw, ctx, scope="household")

    cutoff_iso = (
        (datetime.now(UTC) - timedelta(days=max(0, min(include_recent_days, 30)))).isoformat()
        if include_recent_days > 0
        else ""
    )

    pending_raw: list[dict[str, Any]] = []
    existing_dossiers: list[dict[str, Any]] = []
    raw_ref_count = 0

    for it in visible:
        meta = it.get("metadata") if isinstance(it.get("metadata"), dict) else {}
        layer = str(meta.get("knowledge_layer") or "").lower()
        st = str(it.get("status") or _default_status(str(it.get("type") or "note")))

        if layer in {"raw_ref", "pruned"} or st == "archived":
            if layer == "raw_ref":
                raw_ref_count += 1
            continue

        if _is_pending_raw(it):
            pending_raw.append(it)
            continue

        if cutoff_iso and str(it.get("created_at") or "") >= cutoff_iso and layer != "distilled":
            pending_raw.append(it)
            continue

        if layer == "distilled" or bool(it.get("pinned")):
            existing_dossiers.append(it)

    pending_raw.sort(key=lambda x: str(x.get("created_at") or ""))
    existing_dossiers.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)

    capped_raw = attach_presigned_urls(pending_raw[: max(1, min(limit, 100))])

    # Pull compact recent Wisdom Hatch trades & diffs for investment cross-referencing
    recent_tracker_activity: dict[str, Any] = {}
    try:
        from app.modules import trackers as tr_mod

        tr_data = tr_mod.get_tracked_portfolios_data(ctx.household_id)
        recent_tracker_activity = {
            "last_sync_at": tr_data.get("last_sync_at") or "",
            "recent_diffs": (tr_data.get("recent_diffs") or [])[:5],
            "recent_trades": [
                {
                    "portfolio": p.get("name"),
                    "date": t.get("date"),
                    "ticker": t.get("ticker"),
                    "action": t.get("action"),
                    "allocation_pct": t.get("allocation_pct"),
                    "content": t.get("content"),
                }
                for p in (tr_data.get("portfolios") or [])
                for t in (p.get("recent_trades") or [])[:5]
            ][:15],
        }
    except Exception:
        recent_tracker_activity = {}

    runs = query_prefix(f"HH#{ctx.household_id}", "SYNTH_RUN#")
    runs.sort(key=lambda r: str(r.get("ran_at") or ""), reverse=True)
    last_run = runs[0] if runs else None

    return {
        "today": datetime.now(UTC).strftime("%Y-%m-%d"),
        "pending_raw_count": len(pending_raw),
        "raw_refs_archived_count": raw_ref_count,
        "pending_raw_items": [
            {
                "id": it.get("id"),
                "type": it.get("type"),
                "title": it.get("title"),
                "content": it.get("content"),
                "date": it.get("date"),
                "source": it.get("source"),
                "visibility": it.get("visibility"),
                "tags": it.get("tags") or [],
                "tickers": (it.get("metadata") or {}).get("tickers") or [],
                "wa_forwarded": bool((it.get("metadata") or {}).get("wa_forwarded")),
                "attachments": (it.get("metadata") or {}).get("attachments") or [],
                "created_at": it.get("created_at"),
            }
            for it in capped_raw
        ],
        "existing_dossiers": [
            {
                "id": it.get("id"),
                "type": it.get("type"),
                "title": it.get("title"),
                "content": str(it.get("content") or "")[:1200],
                "pinned": bool(it.get("pinned")),
                "visibility": it.get("visibility"),
                "tags": it.get("tags") or [],
                "tickers": (it.get("metadata") or {}).get("tickers") or [],
                "sentiment": (it.get("metadata") or {}).get("sentiment") or "",
                "source_refs": (it.get("metadata") or {}).get("source_refs") or [],
                "updated_at": it.get("updated_at"),
            }
            for it in existing_dossiers[:40]
        ],
        "recent_tracker_activity": recent_tracker_activity,
        "last_synthesis_run": (
            {
                "ran_at": last_run.get("ran_at"),
                "summary": last_run.get("summary"),
                "upserted_count": last_run.get("upserted_count"),
                "archived_raw_count": last_run.get("archived_raw_count"),
                "pruned_noise_count": last_run.get("pruned_noise_count"),
            }
            if last_run
            else None
        ),
        "synthesis_instructions": _SYNTHESIS_PLAYBOOK,
    }


@router.post("/brain/synthesis-commit")
def commit_synthesis(
    payload: BrainSynthesisCommitRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Atomically upsert distilled Second Brain entries and archive/prune processed raw logs."""
    now = utc_now_iso()
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    pk = f"HH#{ctx.household_id}"

    upserted_items: list[dict[str, Any]] = []
    raw_to_distilled: dict[str, list[str]] = {}

    for entry in payload.upserts:
        existing = get_item(pk, f"BRAIN#{entry.id}") if entry.id else None
        if existing and not _can_access_item(existing, ctx):
            raise HTTPException(status_code=404, detail=f"Brain item not found: {entry.id}")

        item_id = str(existing["id"]) if existing else f"br_{uuid.uuid4().hex[:10]}"
        prev_meta = dict(existing.get("metadata") or {}) if existing else {}

        # Merge source_refs & carry S3 attachments from referenced raw items
        merged_refs: list[str] = list(
            dict.fromkeys(
                [str(r) for r in (prev_meta.get("source_refs") or []) if str(r).strip()]
                + [str(r).strip() for r in entry.source_refs if str(r).strip()]
            )
        )
        carried_atts: list[dict[str, Any]] = list(prev_meta.get("attachments") or [])
        seen_s3 = {str(a.get("s3_key") or "") for a in carried_atts if isinstance(a, dict)}

        for ref_id in merged_refs:
            raw_to_distilled.setdefault(ref_id, [])
            if item_id not in raw_to_distilled[ref_id]:
                raw_to_distilled[ref_id].append(item_id)
            if entry.carry_attachments:
                ref_item = get_item(pk, f"BRAIN#{ref_id}")
                if ref_item and _can_access_item(ref_item, ctx):
                    rm = ref_item.get("metadata")
                    if isinstance(rm, dict) and isinstance(rm.get("attachments"), list):
                        for att in rm["attachments"]:
                            if not isinstance(att, dict):
                                continue
                            s3k = str(att.get("s3_key") or "")
                            if s3k and s3k not in seen_s3:
                                seen_s3.add(s3k)
                                carried_atts.append(
                                    {k: v for k, v in att.items() if k != "url"}
                                )

        tickers = list(
            dict.fromkeys(
                [
                    re.sub(r"[^A-Z0-9.]+", "", str(t).upper())
                    for t in ([*(prev_meta.get("tickers") or []), *entry.tickers])
                    if re.sub(r"[^A-Z0-9.]+", "", str(t).upper())
                ]
            )
        )[:15]

        meta: dict[str, Any] = {
            **prev_meta,
            "knowledge_layer": "distilled",
            "last_synthesized_at": now,
        }
        if merged_refs:
            meta["source_refs"] = merged_refs[:50]
        if carried_atts:
            meta["attachments"] = carried_atts[:20]
        if tickers:
            meta["tickers"] = tickers
        if entry.sentiment and entry.sentiment != "none":
            meta["sentiment"] = entry.sentiment
        if entry.priority:
            meta["priority"] = entry.priority
        if entry.recurrence:
            meta["recurrence"] = entry.recurrence

        tags = _clean_str_list(entry.tags + (["distilled"] if entry.type != "todo" else []))
        keywords = _clean_str_list(
            entry.search_keywords + [t.lower() for t in tickers] + tags,
            limit=24,
        )
        status = (
            str(existing.get("status") or _default_status(entry.type))
            if existing
            else _default_status(entry.type)
        )
        resolved_date = (
            entry.date
            if entry.date is not None
            else (existing or {}).get("date") or today_iso
        )
        resolved_pinned = (
            entry.pinned if existing is None else (entry.pinned or bool(existing.get("pinned")))
        )
        item_doc: dict[str, Any] = {
            **(existing or {}),
            "pk": pk,
            "sk": f"BRAIN#{item_id}",
            "id": item_id,
            "owner_id": str((existing or {}).get("owner_id") or ctx.user_id),
            "type": entry.type,
            "title": entry.title.strip(),
            "content": entry.content.strip(),
            "status": status,
            "date": resolved_date,
            "pinned": resolved_pinned,
            "tags": tags,
            "search_keywords": keywords,
            "visibility": entry.visibility,
            "source": str((existing or {}).get("source") or payload.source),
            "metadata": _normalize_metadata(entry.type, meta),
            "created_at": str((existing or {}).get("created_at") or now),
            "updated_at": now,
        }
        saved = put_item(item_doc)
        upserted_items.append({"id": saved["id"], "type": saved["type"], "title": saved["title"]})

    archived_ids: list[str] = []
    for raw_id in dict.fromkeys(payload.archive_raw_ids):
        raw_doc = get_item(pk, f"BRAIN#{raw_id}")
        if not raw_doc or not _can_access_item(raw_doc, ctx):
            continue
        rm = dict(raw_doc.get("metadata") or {})
        rm["knowledge_layer"] = "raw_ref"
        rm["synthesized_at"] = now
        linked = list(
            dict.fromkeys(
                [str(x) for x in (rm.get("synthesized_into") or [])]
                + raw_to_distilled.get(raw_id, [])
            )
        )
        if linked:
            rm["synthesized_into"] = linked
        raw_doc["status"] = "archived"
        raw_doc["metadata"] = rm
        raw_doc["updated_at"] = now
        put_item(raw_doc)
        archived_ids.append(raw_id)

    pruned_ids: list[str] = []
    for noise_id in dict.fromkeys(payload.prune_noise_ids):
        noise_doc = get_item(pk, f"BRAIN#{noise_id}")
        if not noise_doc or not _can_access_item(noise_doc, ctx):
            continue
        nm = dict(noise_doc.get("metadata") or {})
        nm["knowledge_layer"] = "pruned"
        nm["pruned_at"] = now
        noise_doc["status"] = "archived"
        noise_doc["metadata"] = nm
        noise_doc["updated_at"] = now
        put_item(noise_doc)
        pruned_ids.append(noise_id)

    put_item(
        {
            "pk": pk,
            "sk": f"SYNTH_RUN#{now}",
            "ran_at": now,
            "summary": payload.summary.strip()
            or f"Synthesized {len(archived_ids)} raw items into {len(upserted_items)} notes",
            "upserted_count": len(upserted_items),
            "archived_raw_count": len(archived_ids),
            "pruned_noise_count": len(pruned_ids),
            "upserted_ids": [u["id"] for u in upserted_items],
        }
    )

    return {
        "status": "ok",
        "ran_at": now,
        "upserted": upserted_items,
        "archived_raw_ids": archived_ids,
        "pruned_noise_ids": pruned_ids,
    }
