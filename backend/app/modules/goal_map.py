"""Goal Mind Map Phase 1: Living Goal Graph CRUD & Live Telemetry Resolver.

Stores 4-tier goal graph nodes (`core` -> `pillar` -> `milestone` -> `leaf`) in Arca's
single-table DynamoDB under `pk = HH#{household_id}`, `sk = GOALMAP#NODE#{node_id}`,
enforcing Solo/Household visibility, hierarchy & cycle invariants, and live telemetry
resolution against Financial Goals, Accounts, Portfolios, Net Worth, Workouts, and
Second Brain Todos / Vision Memories.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    CurrencyCode,
    GoalIndicatorType,
    GoalMapLens,
    GoalNodeBatchUpsert,
    GoalNodeBinding,
    GoalNodePatch,
    GoalNodeTier,
    GoalNodeUpsert,
    GoalPillarState,
    utc_now_iso,
)
from app.modules import brain, wealth
from app.services import market

router = APIRouter(prefix="/api/v1", tags=["goal-map"])

AVAILABLE_LENSES: list[GoalMapLens] = ["telemetry", "focus", "alignment"]
ACTIVE_PILLAR_CAP = 3
PORTER_GATE_PROMPT = (
    "Capacity is fixed. Which existing branch moves to maintenance mode to fund this one?"
)
_TIER_ORDER: dict[str, int] = {"core": 0, "pillar": 1, "milestone": 2, "leaf": 3}
_ALLOWED_PARENT_TIERS: dict[str, set[str | None]] = {
    "core": {None},
    "pillar": {None, "core"},
    "milestone": {"pillar", "core"},
    "leaf": {"milestone", "pillar"},
}
_CURRENCY_SYMBOLS: dict[str, str] = {"GBP": "£", "USD": "$", "INR": "₹", "EUR": "€"}
_WORKOUT_METRIC_LABELS: dict[str, tuple[str, str]] = {
    "workouts_7d": ("Workouts (7d)", "workouts"),
    "workouts_30d": ("Workouts (30d)", "workouts"),
    "current_streak_days": ("Workout Streak", "days"),
    "total_workouts": ("Total Workouts", "workouts"),
}


def _effective_pillar_state(node: dict[str, Any]) -> GoalPillarState:
    if str(node.get("status") or "active") == "archived":
        return "archived"
    raw = str(node.get("pillar_state") or "").strip().lower()
    if raw == "active":
        return "active"
    if raw == "maintenance":
        return "maintenance"
    if raw == "archived":
        return "archived"
    if str(node.get("status") or "active") == "paused":
        return "maintenance"
    return "active"


def _effective_indicator_type(node: dict[str, Any]) -> GoalIndicatorType:
    raw = str(node.get("indicator_type") or "").strip().lower()
    if raw == "lagging":
        return "lagging"
    if raw == "leading":
        return "leading"
    if raw == "unclassified":
        return "unclassified"
    tier = str(node.get("tier") or "")
    if tier == "leaf":
        return "leading"
    if tier == "milestone":
        binding = node.get("binding")
        kind = str(binding.get("kind") or "") if isinstance(binding, dict) else ""
        if kind in {"workout_metric", "brain_todo"}:
            return "leading"
        return "lagging"
    return "unclassified"


def _enforce_porter_tradeoff_gate(
    *,
    node_id: str,
    title: str,
    tier: GoalNodeTier,
    next_pillar_state: GoalPillarState,
    next_status: str,
    visibility: str,
    existing: dict[str, Any] | None,
    nodes_by_id: dict[str, dict[str, Any]],
    demote_pillar_id: str | None,
    override_rationale: str | None,
    ctx: AuthContext,
    now: str,
) -> dict[str, Any] | None:
    """Enforce Porter's soft cap of 3 active Primary Branches.

    Returns a trade-off audit log entry if a swap or explicit override occurred, or raises
    HTTP 409 with `TRADE_OFF_GATE_REQUIRED` when attempting to activate a 4th active pillar
    without demoting an existing active pillar or recording an explicit override rationale.
    """
    if tier != "pillar" or next_pillar_state != "active" or next_status == "archived":
        return None

    # Editing an already-active pillar does not increase active pillar count
    if (
        existing is not None
        and str(existing.get("tier") or "") == "pillar"
        and str(existing.get("status") or "active") != "archived"
        and _effective_pillar_state(existing) == "active"
    ):
        return None

    other_active_pillars = [
        n
        for n in nodes_by_id.values()
        if str(n.get("id") or "") != node_id
        and _can_access_node(n, ctx)
        and str(n.get("tier") or "") == "pillar"
        and str(n.get("status") or "active") != "archived"
        and _effective_pillar_state(n) == "active"
    ]
    if len(other_active_pillars) < ACTIVE_PILLAR_CAP:
        return None

    pk = f"HH#{ctx.household_id}"
    trade_id = f"trd_{uuid.uuid4().hex[:8]}"

    if demote_pillar_id:
        target = nodes_by_id.get(demote_pillar_id)
        if (
            not target
            or not _can_access_node(target, ctx)
            or str(target.get("tier") or "") != "pillar"
            or str(target.get("status") or "active") == "archived"
            or _effective_pillar_state(target) != "active"
            or str(target.get("id") or "") == node_id
        ):
            raise HTTPException(
                status_code=400,
                detail="demote_pillar_id must reference another currently active pillar",
            )
        demoted = dict(target)
        demoted["pillar_state"] = "maintenance"
        demoted["updated_at"] = now
        saved_demoted = put_item(demoted)
        nodes_by_id[demote_pillar_id] = saved_demoted
        trade_entry = {
            "pk": pk,
            "sk": f"GOALMAP#TRADEOFF#{now}#{trade_id}",
            "id": trade_id,
            "actor_id": ctx.user_id,
            "visibility": visibility,
            "action": "swap_to_maintenance",
            "activated_pillar_id": node_id,
            "activated_pillar_title": title,
            "demoted_pillar_id": demote_pillar_id,
            "demoted_pillar_title": str(saved_demoted.get("title") or ""),
            "rationale": (
                override_rationale.strip()
                if override_rationale and override_rationale.strip()
                else (
                    f"Moved '{saved_demoted.get('title')}' to maintenance mode "
                    f"to fund '{title}'."
                )
            ),
            "active_count_after": len(other_active_pillars),
            "created_at": now,
        }
        return put_item(trade_entry)

    clean_override = (override_rationale or "").strip()
    if len(clean_override) >= 5:
        trade_entry = {
            "pk": pk,
            "sk": f"GOALMAP#TRADEOFF#{now}#{trade_id}",
            "id": trade_id,
            "actor_id": ctx.user_id,
            "visibility": visibility,
            "action": "explicit_override",
            "activated_pillar_id": node_id,
            "activated_pillar_title": title,
            "demoted_pillar_id": None,
            "demoted_pillar_title": None,
            "rationale": clean_override,
            "active_count_after": len(other_active_pillars) + 1,
            "created_at": now,
        }
        return put_item(trade_entry)

    raise HTTPException(
        status_code=409,
        detail={
            "code": "TRADE_OFF_GATE_REQUIRED",
            "message": PORTER_GATE_PROMPT,
            "active_pillar_cap": ACTIVE_PILLAR_CAP,
            "active_pillar_count": len(other_active_pillars),
            "active_pillars": [
                {
                    "id": str(p["id"]),
                    "title": str(p.get("title") or ""),
                    "visibility": str(p.get("visibility") or "solo"),
                }
                for p in other_active_pillars
            ],
        },
    )


def _can_access_node(node: dict[str, Any], ctx: AuthContext) -> bool:
    vis = str(node.get("visibility") or "solo")
    if vis == "solo":
        return str(node.get("owner_id") or "") == ctx.user_id
    return True


def _visible_nodes(
    nodes: list[dict[str, Any]],
    ctx: AuthContext,
    scope: str = "household",
) -> list[dict[str, Any]]:
    visible: list[dict[str, Any]] = []
    for node in nodes:
        owner = str(node.get("owner_id") or "")
        vis = str(node.get("visibility") or "solo")
        if vis == "solo":
            if owner == ctx.user_id:
                visible.append(node)
        else:
            if scope == "solo":
                if owner == ctx.user_id:
                    visible.append(node)
            else:
                visible.append(node)
    return visible


def _normalize_binding(raw: GoalNodeBinding | dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, GoalNodeBinding):
        data = raw.model_dump(exclude_none=True)
    elif isinstance(raw, dict):
        kind = str(raw.get("kind") or "").strip()
        if not kind:
            return None
        data = {k: v for k, v in raw.items() if v is not None and v != ""}
    else:
        return None
    if data.get("todo_tag"):
        data["todo_tag"] = str(data["todo_tag"]).strip().lower().lstrip("#")
    return data


def _format_num(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}"
    if abs(value) >= 100:
        return f"{value:,.1f}".rstrip("0").rstrip(".")
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _format_money(value: float, currency: str) -> str:
    sym = _CURRENCY_SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if abs_val >= 1000:
        return f"{sign}{sym}{abs_val:,.0f}"
    if abs(abs_val - round(abs_val)) < 1e-6:
        return f"{sign}{sym}{int(round(abs_val)):,}"
    return f"{sign}{sym}{abs_val:,.2f}"


def _validate_hierarchy_and_cycles(
    *,
    node_id: str,
    tier: GoalNodeTier,
    parent_id: str | None,
    nodes_by_id: dict[str, dict[str, Any]],
    ctx: AuthContext,
) -> None:
    allowed_parents = _ALLOWED_PARENT_TIERS[tier]
    if parent_id is None:
        if None not in allowed_parents:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Node tier '{tier}' requires a parent_id "
                    f"(allowed parent tiers: {sorted(p for p in allowed_parents if p)})"
                ),
            )
    else:
        if parent_id == node_id:
            raise HTTPException(status_code=400, detail="Node cannot be its own parent")
        parent = nodes_by_id.get(parent_id)
        if not parent or not _can_access_node(parent, ctx):
            raise HTTPException(status_code=404, detail=f"Parent node '{parent_id}' not found")
        parent_tier = str(parent.get("tier") or "")
        if parent_tier not in allowed_parents:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Invalid hierarchy: '{tier}' cannot have parent of tier '{parent_tier}'"
                ),
            )
        # Walk up ancestor chain to prevent cycles
        visited: set[str] = {node_id}
        cursor: str | None = parent_id
        while cursor:
            if cursor in visited:
                raise HTTPException(
                    status_code=400, detail="Circular parent relationship detected"
                )
            visited.add(cursor)
            anc = nodes_by_id.get(cursor)
            cursor = str(anc.get("parent_id")) if anc and anc.get("parent_id") else None

    # Ensure existing direct children remain valid if this node's tier changed
    for child in nodes_by_id.values():
        if str(child.get("id") or "") == node_id:
            continue
        if child.get("parent_id") == node_id:
            child_tier = str(child.get("tier") or "")
            allowed_for_child = _ALLOWED_PARENT_TIERS.get(child_tier, set())
            if tier not in allowed_for_child:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Cannot change tier to '{tier}' while child "
                        f"'{child.get('id')}' has tier '{child_tier}'"
                    ),
                )


def _compute_all_exercise_prs(brain_items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Compute complete exercise PR lookup across all non-archived workouts (untruncated)."""
    prs: dict[str, dict[str, Any]] = {}
    for item in brain_items:
        if item.get("type") != "workout" or str(item.get("status") or "active") == "archived":
            continue
        d_str = str(item.get("date") or "")[:10]
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        exercises = meta.get("exercises") if isinstance(meta, dict) else []
        if not isinstance(exercises, list):
            continue
        for ex in exercises:
            if not isinstance(ex, dict) or not ex.get("name"):
                continue
            raw_name = str(ex["name"]).strip()
            key = raw_name.lower()
            weight = brain._safe_float(ex.get("weight_kg"))
            dist = brain._safe_float(ex.get("distance_km"))
            rec = prs.get(key)
            if not rec:
                prs[key] = {
                    "exercise": raw_name,
                    "max_weight_kg": weight,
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
                if dist is not None and (
                    rec["max_distance_km"] is None or dist > rec["max_distance_km"]
                ):
                    rec["max_distance_km"] = dist
    return prs


def _quote_portfolios_gbp(
    portfolio_ids: set[str],
    rates: dict[str, float],
) -> dict[str, float]:
    """Batch-fetch live valuations (in GBP) for the requested portfolio IDs."""
    if not portfolio_ids:
        return {}
    holdings_by_port: dict[str, list[dict[str, Any]]] = {}
    unique_specs: dict[str, tuple[float, str, str]] = {}
    for pid in portfolio_ids:
        rows = query_prefix(f"PORT#{pid}", "HOLDING#")
        holdings_by_port[pid] = rows
        for h in rows:
            tk = str(h.get("ticker") or "").upper()
            shares = float(h.get("shares") or 0.0)
            if not tk or shares <= 0:
                continue
            if tk not in unique_specs:
                unique_specs[tk] = (
                    float(h.get("avg_cost") or 0.0),
                    str(h.get("name") or ""),
                    str(h.get("currency") or ""),
                )

    def _quote_one(tk: str, spec: tuple[float, str, str]) -> dict[str, Any]:
        fallback, h_name, h_curr = spec
        if market.is_indian_mf_holding(tk, currency=h_curr, name=h_name):
            return market.get_indian_mf_quote(tk, fallback_price=fallback, name=h_name)
        return market.get_live_quote(tk, fallback)

    quotes: dict[str, dict[str, Any]] = {}
    if unique_specs:
        with ThreadPoolExecutor(max_workers=min(12, len(unique_specs))) as pool:
            futs = {tk: pool.submit(_quote_one, tk, spec) for tk, spec in unique_specs.items()}
            for tk, fut in futs.items():
                quotes[tk] = fut.result()

    values_gbp: dict[str, float] = {}
    for pid, rows in holdings_by_port.items():
        total_gbp = 0.0
        for h in rows:
            tk = str(h.get("ticker") or "").upper()
            shares = float(h.get("shares") or 0.0)
            if not tk or shares <= 0:
                continue
            avg_cost = float(h.get("avg_cost") or 0.0)
            q = quotes.get(tk) or {"price": avg_cost, "currency": "USD"}
            px = float(q.get("price") or avg_cost)
            h_curr = str(h.get("currency") or q.get("currency") or "USD")
            total_gbp += market.convert_amount(shares * px, h_curr, "GBP", rates)
        values_gbp[pid] = round(total_gbp, 2)
    return values_gbp


def _compute_health(
    *,
    progress_pct: float | None,
    is_completed: bool,
    status: str,
    due_date: str | None,
    has_binding: bool,
    binding_resolved: bool,
    today_iso: str,
) -> Literal["green", "amber", "red", "neutral"]:
    if status == "completed" or is_completed:
        return "green"
    if due_date and due_date < today_iso:
        return "red"
    if has_binding and not binding_resolved and progress_pct is None:
        return "red"
    if progress_pct is None:
        return "neutral"
    if progress_pct >= 70.0:
        return "green"
    if progress_pct >= 35.0:
        return "amber"
    return "red"


def _resolve_graph(
    *,
    raw_nodes: list[dict[str, Any]],
    ctx: AuthContext,
    scope: str = "household",
    currency: CurrencyCode = "GBP",
    lens: GoalMapLens = "telemetry",
    include_archived: bool = False,
) -> dict[str, Any]:
    visible = _visible_nodes(raw_nodes, ctx, scope=scope)
    if not include_archived:
        visible = [n for n in visible if str(n.get("status") or "active") != "archived"]

    visible.sort(
        key=lambda n: (
            _TIER_ORDER.get(str(n.get("tier") or "leaf"), 9),
            int(n.get("sort_order") or 0),
            str(n.get("created_at") or ""),
            str(n.get("id") or ""),
        )
    )

    pk = f"HH#{ctx.household_id}"
    binding_kinds: set[str] = set()
    for n in visible:
        b = n.get("binding")
        if isinstance(b, dict) and b.get("kind"):
            binding_kinds.add(str(b["kind"]))

    need_fx = bool(binding_kinds & {"financial_goal", "account", "portfolio", "net_worth"})
    need_accounts = bool(binding_kinds & {"financial_goal", "account", "net_worth"})
    need_goals = "financial_goal" in binding_kinds
    need_portfolios = bool(binding_kinds & {"portfolio", "net_worth"})
    need_brain = bool(
        binding_kinds & {"workout_pr", "workout_metric", "brain_todo", "brain_memory"}
    )

    rates: dict[str, float] = market.get_fx_rates() if need_fx else {"GBP": 1.0}

    goals_by_id: dict[str, dict[str, Any]] = {}
    goal_linked_port_ids: set[str] = set()
    goal_linked_acc_ids: set[str] = set()
    if need_goals:
        for g in query_prefix(pk, "GOAL#"):
            if str(g.get("sk", "")).count("#") == 1:
                gid = str(g["id"])
                goals_by_id[gid] = g
                for pid in g.get("linked_portfolio_ids") or []:
                    goal_linked_port_ids.add(str(pid))
                for aid in g.get("linked_account_ids") or []:
                    goal_linked_acc_ids.add(str(aid))
        if goal_linked_port_ids:
            need_portfolios = True

    accounts_by_id: dict[str, dict[str, Any]] = {}
    scoped_accounts: list[dict[str, Any]] = []
    if need_accounts:
        raw_accs = query_prefix(pk, "ACC#")
        if scope == "solo":
            raw_accs = [a for a in raw_accs if a.get("owner_id") == ctx.user_id]
        bound_acc_ids = {
            str(n["binding"].get("entity_id"))
            for n in visible
            if isinstance(n.get("binding"), dict)
            and n["binding"].get("kind") == "account"
            and n["binding"].get("entity_id")
        }
        relevant_gold = any(
            a.get("account_class") == "gold"
            and float(a.get("weight_grams") or 0.0) > 0
            and (
                "net_worth" in binding_kinds
                or str(a.get("id")) in bound_acc_ids
                or str(a.get("id")) in goal_linked_acc_ids
            )
            for a in raw_accs
        )
        c_prices = market.get_commodity_prices_per_gram(rates) if relevant_gold else None
        for a in raw_accs:
            enriched = (
                wealth._reprice_commodity_account(a, rates, c_prices)
                if c_prices is not None
                else a
            )
            scoped_accounts.append(enriched)
            accounts_by_id[str(enriched["id"])] = enriched

    portfolios_by_id: dict[str, dict[str, Any]] = {}
    portfolio_values_gbp: dict[str, float] = {}
    if need_portfolios:
        raw_ports = [
            p for p in query_prefix(pk, "PORT#") if str(p.get("sk", "")).count("#") == 1
        ]
        if scope == "solo":
            raw_ports = [p for p in raw_ports if p.get("owner_id") == ctx.user_id]
        for p in raw_ports:
            portfolios_by_id[str(p["id"])] = p

        pids_to_quote: set[str] = set()
        if "net_worth" in binding_kinds:
            pids_to_quote.update(portfolios_by_id.keys())
        for n in visible:
            b = n.get("binding")
            if isinstance(b, dict) and b.get("kind") == "portfolio" and b.get("entity_id"):
                pid = str(b["entity_id"])
                if pid in portfolios_by_id:
                    pids_to_quote.add(pid)
        for pid in goal_linked_port_ids:
            if pid in portfolios_by_id:
                pids_to_quote.add(pid)
        portfolio_values_gbp = _quote_portfolios_gbp(pids_to_quote, rates)

    live_net_worth_gbp: float | None = None
    if "net_worth" in binding_kinds:
        assets_gbp = sum(portfolio_values_gbp.get(pid, 0.0) for pid in portfolios_by_id)
        liab_gbp = 0.0
        for a in scoped_accounts:
            if a.get("account_class") == "brokerage":
                continue
            bal_gbp = market.convert_amount(
                float(a.get("balance") or 0.0),
                str(a.get("currency") or "GBP"),
                "GBP",
                rates,
            )
            if a.get("classification") == "liability":
                liab_gbp += bal_gbp
            else:
                assets_gbp += bal_gbp
        live_net_worth_gbp = round(assets_gbp - liab_gbp, 2)

    visible_brain: list[dict[str, Any]] = []
    brain_by_id: dict[str, dict[str, Any]] = {}
    workout_stats: dict[str, Any] | None = None
    all_exercise_prs: dict[str, dict[str, Any]] = {}
    if need_brain:
        all_brain = query_prefix(pk, "BRAIN#")
        visible_brain = brain._visible_items(all_brain, ctx, scope=scope)
        for b_item in visible_brain:
            brain_by_id[str(b_item["id"])] = b_item
        if binding_kinds & {"workout_pr", "workout_metric"}:
            workout_stats = brain.compute_workout_stats(visible_brain)
            all_exercise_prs = _compute_all_exercise_prs(visible_brain)

    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")

    def _resolve_direct_telemetry(node: dict[str, Any]) -> dict[str, Any]:
        status = str(node.get("status") or "active")
        binding = _normalize_binding(node.get("binding"))
        if not binding:
            if str(node.get("tier")) == "leaf":
                is_done = status == "completed"
                return {
                    "source": "manual",
                    "resolved": True,
                    "binding_kind": None,
                    "entity_id": None,
                    "entity_label": None,
                    "metric": "completion",
                    "current_value": 1.0 if is_done else 0.0,
                    "target_value": 1.0,
                    "unit": "status",
                    "progress_pct": 100.0 if is_done else 0.0,
                    "display_value": (
                        "Completed" if is_done else ("Paused" if status == "paused" else "Active")
                    ),
                    "is_completed": is_done,
                    "vision_excerpt": None,
                    "warning": None,
                }
            if status == "completed":
                return {
                    "source": "manual",
                    "resolved": True,
                    "binding_kind": None,
                    "entity_id": None,
                    "entity_label": None,
                    "metric": None,
                    "current_value": None,
                    "target_value": None,
                    "unit": None,
                    "progress_pct": 100.0,
                    "display_value": "Completed",
                    "is_completed": True,
                    "vision_excerpt": None,
                    "warning": None,
                }
            return {
                "source": "none",
                "resolved": True,
                "binding_kind": None,
                "entity_id": None,
                "entity_label": None,
                "metric": None,
                "current_value": None,
                "target_value": None,
                "unit": None,
                "progress_pct": None,
                "display_value": "",
                "is_completed": False,
                "vision_excerpt": None,
                "warning": None,
            }

        kind = str(binding["kind"])
        entity_id = binding.get("entity_id")
        target_raw = binding.get("target_value")
        target_val = float(target_raw) if target_raw is not None else None
        bind_curr = str(binding.get("currency") or "GBP")

        if kind == "financial_goal":
            goal = goals_by_id.get(str(entity_id or ""))
            if not goal:
                return {
                    "source": "binding",
                    "resolved": False,
                    "binding_kind": kind,
                    "entity_id": entity_id,
                    "entity_label": None,
                    "metric": "progress",
                    "current_value": None,
                    "target_value": None,
                    "unit": currency,
                    "progress_pct": None,
                    "display_value": "Linked goal missing",
                    "is_completed": status == "completed",
                    "vision_excerpt": None,
                    "warning": "Linked financial goal not found",
                }
            linked_accs = [str(x) for x in (goal.get("linked_account_ids") or [])]
            linked_ports = [str(x) for x in (goal.get("linked_portfolio_ids") or [])]
            if linked_accs or linked_ports:
                linked_sum_gbp = 0.0
                for aid in linked_accs:
                    acc = accounts_by_id.get(aid)
                    if not acc:
                        continue
                    bal_gbp = market.convert_amount(
                        float(acc.get("balance") or 0.0),
                        str(acc.get("currency") or "GBP"),
                        "GBP",
                        rates,
                    )
                    linked_sum_gbp += (
                        -bal_gbp if acc.get("classification") == "liability" else bal_gbp
                    )
                for pid in linked_ports:
                    linked_sum_gbp += portfolio_values_gbp.get(pid, 0.0)
                cur_gbp = max(0.0, linked_sum_gbp)
            else:
                cur_gbp = float(goal.get("current_gbp") or 0.0)
            tgt_gbp = float(goal.get("target_gbp") or 0.0)
            cur_disp = round(market.convert_amount(cur_gbp, "GBP", currency, rates), 2)
            tgt_disp = round(market.convert_amount(tgt_gbp, "GBP", currency, rates), 2)
            pct = (
                round(min(100.0, max(0.0, (cur_gbp / tgt_gbp) * 100.0)), 1)
                if tgt_gbp > 0
                else 0.0
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": str(goal["id"]),
                "entity_label": str(goal.get("title") or "Financial Goal"),
                "metric": "progress",
                "current_value": cur_disp,
                "target_value": tgt_disp,
                "unit": currency,
                "progress_pct": pct,
                "display_value": (
                    f"{_format_money(cur_disp, currency)} / {_format_money(tgt_disp, currency)}"
                ),
                "is_completed": pct >= 100.0 or status == "completed",
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "account":
            acc = accounts_by_id.get(str(entity_id or ""))
            if not acc:
                return {
                    "source": "binding",
                    "resolved": False,
                    "binding_kind": kind,
                    "entity_id": entity_id,
                    "entity_label": None,
                    "metric": "balance",
                    "current_value": None,
                    "target_value": target_val,
                    "unit": currency,
                    "progress_pct": None,
                    "display_value": "Linked account missing",
                    "is_completed": status == "completed",
                    "vision_excerpt": None,
                    "warning": "Linked account not found",
                }
            bal_disp = round(
                market.convert_amount(
                    float(acc.get("balance") or 0.0),
                    str(acc.get("currency") or "GBP"),
                    currency,
                    rates,
                ),
                2,
            )
            tgt_disp = (
                round(market.convert_amount(target_val, bind_curr, currency, rates), 2)
                if target_val is not None
                else None
            )
            pct = (
                round(min(100.0, max(0.0, (bal_disp / tgt_disp) * 100.0)), 1)
                if tgt_disp and tgt_disp > 0
                else None
            )
            disp = (
                f"{_format_money(bal_disp, currency)} / {_format_money(tgt_disp, currency)}"
                if tgt_disp is not None
                else _format_money(bal_disp, currency)
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": str(acc["id"]),
                "entity_label": str(acc.get("name") or "Account"),
                "metric": "balance",
                "current_value": bal_disp,
                "target_value": tgt_disp,
                "unit": currency,
                "progress_pct": pct,
                "display_value": disp,
                "is_completed": bool((pct is not None and pct >= 100.0) or status == "completed"),
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "portfolio":
            port = portfolios_by_id.get(str(entity_id or ""))
            if not port:
                return {
                    "source": "binding",
                    "resolved": False,
                    "binding_kind": kind,
                    "entity_id": entity_id,
                    "entity_label": None,
                    "metric": "value",
                    "current_value": None,
                    "target_value": target_val,
                    "unit": currency,
                    "progress_pct": None,
                    "display_value": "Linked portfolio missing",
                    "is_completed": status == "completed",
                    "vision_excerpt": None,
                    "warning": "Linked portfolio not found",
                }
            val_gbp = portfolio_values_gbp.get(str(port["id"]), 0.0)
            val_disp = round(market.convert_amount(val_gbp, "GBP", currency, rates), 2)
            tgt_disp = (
                round(market.convert_amount(target_val, bind_curr, currency, rates), 2)
                if target_val is not None
                else None
            )
            pct = (
                round(min(100.0, max(0.0, (val_disp / tgt_disp) * 100.0)), 1)
                if tgt_disp and tgt_disp > 0
                else None
            )
            disp = (
                f"{_format_money(val_disp, currency)} / {_format_money(tgt_disp, currency)}"
                if tgt_disp is not None
                else _format_money(val_disp, currency)
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": str(port["id"]),
                "entity_label": str(port.get("name") or "Portfolio"),
                "metric": "value",
                "current_value": val_disp,
                "target_value": tgt_disp,
                "unit": currency,
                "progress_pct": pct,
                "display_value": disp,
                "is_completed": bool((pct is not None and pct >= 100.0) or status == "completed"),
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "net_worth":
            nw_gbp = live_net_worth_gbp or 0.0
            nw_disp = round(market.convert_amount(nw_gbp, "GBP", currency, rates), 2)
            tgt_disp = (
                round(market.convert_amount(target_val, bind_curr, currency, rates), 2)
                if target_val is not None
                else None
            )
            pct = (
                round(min(100.0, max(0.0, (nw_disp / tgt_disp) * 100.0)), 1)
                if tgt_disp and tgt_disp > 0
                else None
            )
            disp = (
                f"{_format_money(nw_disp, currency)} / {_format_money(tgt_disp, currency)}"
                if tgt_disp is not None
                else _format_money(nw_disp, currency)
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": None,
                "entity_label": (
                    "Personal Net Worth" if scope == "solo" else "Household Net Worth"
                ),
                "metric": "value",
                "current_value": nw_disp,
                "target_value": tgt_disp,
                "unit": currency,
                "progress_pct": pct,
                "display_value": disp,
                "is_completed": bool((pct is not None and pct >= 100.0) or status == "completed"),
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "workout_pr":
            ex_query = str(binding.get("exercise_name") or "").strip()
            ex_key = ex_query.lower()
            pr = all_exercise_prs.get(ex_key)
            if not pr and ex_key:
                for k, rec in all_exercise_prs.items():
                    if ex_key in k or k in ex_key:
                        pr = rec
                        break
            req_metric = str(binding.get("metric") or "")
            if not pr:
                unit = "km" if req_metric == "max_distance_km" else "kg"
                return {
                    "source": "binding",
                    "resolved": False,
                    "binding_kind": kind,
                    "entity_id": None,
                    "entity_label": ex_query or "Exercise PR",
                    "metric": req_metric or "max_weight_kg",
                    "current_value": 0.0,
                    "target_value": target_val,
                    "unit": unit,
                    "progress_pct": 0.0 if target_val else None,
                    "display_value": (
                        f"0 / {_format_num(target_val)} {unit}"
                        if target_val is not None
                        else "No PR logged"
                    ),
                    "is_completed": status == "completed",
                    "vision_excerpt": None,
                    "warning": f"No workout PR found for '{ex_query or 'exercise'}'",
                }
            if req_metric == "max_distance_km" or (
                req_metric != "max_weight_kg"
                and pr.get("max_weight_kg") is None
                and pr.get("max_distance_km") is not None
            ):
                metric_name = "max_distance_km"
                unit = "km"
                cur_val = float(pr.get("max_distance_km") or 0.0)
            else:
                metric_name = "max_weight_kg"
                unit = "kg"
                cur_val = float(pr.get("max_weight_kg") or 0.0)
            pct = (
                round(min(100.0, max(0.0, (cur_val / target_val) * 100.0)), 1)
                if target_val and target_val > 0
                else None
            )
            disp = (
                f"{_format_num(cur_val)} / {_format_num(target_val)} {unit}"
                if target_val is not None
                else f"{_format_num(cur_val)} {unit} PR"
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": None,
                "entity_label": str(pr.get("exercise") or ex_query),
                "metric": metric_name,
                "current_value": round(cur_val, 2),
                "target_value": target_val,
                "unit": unit,
                "progress_pct": pct,
                "display_value": disp,
                "is_completed": bool((pct is not None and pct >= 100.0) or status == "completed"),
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "workout_metric":
            metric_key = str(binding.get("metric") or "workouts_7d")
            if metric_key not in _WORKOUT_METRIC_LABELS:
                metric_key = "workouts_7d"
            label, unit = _WORKOUT_METRIC_LABELS[metric_key]
            cur_val = float((workout_stats or {}).get(metric_key, 0))
            pct = (
                round(min(100.0, max(0.0, (cur_val / target_val) * 100.0)), 1)
                if target_val and target_val > 0
                else None
            )
            disp = (
                f"{_format_num(cur_val)} / {_format_num(target_val)} {unit}"
                if target_val is not None
                else f"{_format_num(cur_val)} {unit}"
            )
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": None,
                "entity_label": label,
                "metric": metric_key,
                "current_value": cur_val,
                "target_value": target_val,
                "unit": unit,
                "progress_pct": pct,
                "display_value": disp,
                "is_completed": bool((pct is not None and pct >= 100.0) or status == "completed"),
                "vision_excerpt": None,
                "warning": None,
            }

        if kind == "brain_todo":
            todo_tag = str(binding.get("todo_tag") or "").strip().lower().lstrip("#")
            if entity_id:
                todo = brain_by_id.get(str(entity_id))
                if not todo or todo.get("type") != "todo":
                    return {
                        "source": "binding",
                        "resolved": False,
                        "binding_kind": kind,
                        "entity_id": entity_id,
                        "entity_label": None,
                        "metric": "completion",
                        "current_value": None,
                        "target_value": 1.0,
                        "unit": "todos",
                        "progress_pct": None,
                        "display_value": "Linked todo missing",
                        "is_completed": status == "completed",
                        "vision_excerpt": None,
                        "warning": "Linked Second Brain todo not found",
                    }
                is_done = str(todo.get("status") or "open") == "done"
                return {
                    "source": "binding",
                    "resolved": True,
                    "binding_kind": kind,
                    "entity_id": str(todo["id"]),
                    "entity_label": str(todo.get("title") or "Todo"),
                    "metric": "completion",
                    "current_value": 1.0 if is_done else 0.0,
                    "target_value": 1.0,
                    "unit": "todos",
                    "progress_pct": 100.0 if is_done else 0.0,
                    "display_value": "Done" if is_done else "Open",
                    "is_completed": is_done or status == "completed",
                    "vision_excerpt": None,
                    "warning": None,
                }
            if todo_tag:
                matching = [
                    it
                    for it in visible_brain
                    if it.get("type") == "todo"
                    and str(it.get("status") or "open") != "archived"
                    and todo_tag in {str(t).lower() for t in (it.get("tags") or [])}
                ]
                if not matching:
                    return {
                        "source": "binding",
                        "resolved": False,
                        "binding_kind": kind,
                        "entity_id": None,
                        "entity_label": f"#{todo_tag} todos",
                        "metric": "completion",
                        "current_value": 0.0,
                        "target_value": 0.0,
                        "unit": "todos",
                        "progress_pct": None,
                        "display_value": f"No #{todo_tag} todos",
                        "is_completed": status == "completed",
                        "vision_excerpt": None,
                        "warning": f"No Second Brain todos found with tag #{todo_tag}",
                    }
                done_cnt = sum(1 for it in matching if str(it.get("status")) == "done")
                total_cnt = len(matching)
                pct = round((done_cnt / total_cnt) * 100.0, 1)
                return {
                    "source": "binding",
                    "resolved": True,
                    "binding_kind": kind,
                    "entity_id": None,
                    "entity_label": f"#{todo_tag} todos",
                    "metric": "completion",
                    "current_value": float(done_cnt),
                    "target_value": float(total_cnt),
                    "unit": "todos",
                    "progress_pct": pct,
                    "display_value": f"{done_cnt} / {total_cnt} done",
                    "is_completed": done_cnt == total_cnt or status == "completed",
                    "vision_excerpt": None,
                    "warning": None,
                }
            return {
                "source": "binding",
                "resolved": False,
                "binding_kind": kind,
                "entity_id": None,
                "entity_label": None,
                "metric": "completion",
                "current_value": None,
                "target_value": None,
                "unit": "todos",
                "progress_pct": None,
                "display_value": "Unconfigured todo link",
                "is_completed": status == "completed",
                "vision_excerpt": None,
                "warning": "Specify entity_id or todo_tag for brain_todo binding",
            }

        if kind == "brain_memory":
            mem = brain_by_id.get(str(entity_id or ""))
            if not mem:
                return {
                    "source": "binding",
                    "resolved": False,
                    "binding_kind": kind,
                    "entity_id": entity_id,
                    "entity_label": None,
                    "metric": None,
                    "current_value": None,
                    "target_value": None,
                    "unit": None,
                    "progress_pct": None,
                    "display_value": "Linked memory missing",
                    "is_completed": status == "completed",
                    "vision_excerpt": None,
                    "warning": "Linked Second Brain memory not found",
                }
            content = str(mem.get("content") or "").strip()
            excerpt = content[:240] + ("…" if len(content) > 240 else "") if content else ""
            return {
                "source": "binding",
                "resolved": True,
                "binding_kind": kind,
                "entity_id": str(mem["id"]),
                "entity_label": str(mem.get("title") or "Vision Memory"),
                "metric": None,
                "current_value": None,
                "target_value": None,
                "unit": None,
                "progress_pct": None,
                "display_value": str(mem.get("title") or "Vision Memory"),
                "is_completed": status == "completed",
                "vision_excerpt": excerpt,
                "warning": None,
            }

        return {
            "source": "binding",
            "resolved": False,
            "binding_kind": kind,
            "entity_id": entity_id,
            "entity_label": None,
            "metric": None,
            "current_value": None,
            "target_value": target_val,
            "unit": None,
            "progress_pct": None,
            "display_value": "Unsupported binding",
            "is_completed": status == "completed",
            "vision_excerpt": None,
            "warning": f"Unsupported binding kind '{kind}'",
        }

    # Build direct telemetry & parent->children adjacency
    direct_telemetry: dict[str, dict[str, Any]] = {}
    children_by_parent: dict[str, list[str]] = {}
    nodes_by_id: dict[str, dict[str, Any]] = {}
    for n in visible:
        nid = str(n["id"])
        nodes_by_id[nid] = n
        direct_telemetry[nid] = _resolve_direct_telemetry(n)
        pid = str(n.get("parent_id") or "")
        if pid:
            children_by_parent.setdefault(pid, []).append(nid)

    # Bottom-up rollup: leaf -> milestone -> pillar -> core
    for tier_name in ("milestone", "pillar", "core"):
        for n in visible:
            if str(n.get("tier")) != tier_name:
                continue
            nid = str(n["id"])
            tel = direct_telemetry[nid]
            if tel["progress_pct"] is not None:
                continue
            child_ids = children_by_parent.get(nid, [])
            child_pcts: list[float] = []
            done_children = 0
            for cid in child_ids:
                c_tel = direct_telemetry.get(cid)
                if not c_tel:
                    continue
                if c_tel.get("is_completed"):
                    done_children += 1
                if c_tel.get("progress_pct") is not None:
                    child_pcts.append(float(c_tel["progress_pct"]))
            if child_pcts:
                avg_pct = round(sum(child_pcts) / len(child_pcts), 1)
                tel["progress_pct"] = avg_pct
                if tel["source"] == "none":
                    tel["source"] = "rollup"
                if tier_name == "milestone":
                    tel["display_value"] = f"{done_children}/{len(child_ids)} actions"
                    tel["is_completed"] = bool(
                        len(child_ids) > 0 and done_children == len(child_ids)
                    ) or str(n.get("status")) == "completed"
                elif not tel["display_value"]:
                    tel["display_value"] = f"{avg_pct:.0f}% avg"

    resolved_nodes: list[dict[str, Any]] = []
    counts_by_tier: dict[str, int] = {"core": 0, "pillar": 0, "milestone": 0, "leaf": 0}
    pillar_health_counts: dict[str, int] = {"green": 0, "amber": 0, "red": 0, "neutral": 0}
    pillar_pcts: list[float] = []
    milestone_pcts: list[float] = []
    completed_leaves = 0
    total_leaves = 0
    active_pillar_count = 0
    maintenance_pillar_count = 0

    for n in visible:
        nid = str(n["id"])
        tier = str(n.get("tier") or "leaf")
        status = str(n.get("status") or "active")
        pillar_state = _effective_pillar_state(n)
        indicator_type = _effective_indicator_type(n)
        due_date = str(n.get("due_date")) if n.get("due_date") else None
        binding = _normalize_binding(n.get("binding"))
        tel = direct_telemetry[nid]
        health = _compute_health(
            progress_pct=tel["progress_pct"],
            is_completed=bool(tel["is_completed"]),
            status=status,
            due_date=due_date,
            has_binding=binding is not None,
            binding_resolved=bool(tel["resolved"]),
            today_iso=today_iso,
        )

        counts_by_tier[tier] = counts_by_tier.get(tier, 0) + 1
        if tier == "pillar":
            pillar_health_counts[health] = pillar_health_counts.get(health, 0) + 1
            if status != "archived":
                if pillar_state == "active":
                    active_pillar_count += 1
                elif pillar_state == "maintenance":
                    maintenance_pillar_count += 1
            if tel["progress_pct"] is not None:
                pillar_pcts.append(float(tel["progress_pct"]))
        elif tier == "milestone" and tel["progress_pct"] is not None:
            milestone_pcts.append(float(tel["progress_pct"]))
        elif tier == "leaf":
            total_leaves += 1
            if tel["is_completed"] or status == "completed":
                completed_leaves += 1

        resolved_nodes.append(
            {
                "id": nid,
                "owner_id": str(n.get("owner_id") or ""),
                "visibility": str(n.get("visibility") or "solo"),
                "tier": tier,
                "parent_id": n.get("parent_id"),
                "title": str(n.get("title") or ""),
                "description": str(n.get("description") or ""),
                "status": status,
                "pillar_state": pillar_state,
                "indicator_type": indicator_type,
                "deferral_count": int(n.get("deferral_count") or 0),
                "last_progress_at": n.get("last_progress_at"),
                "override_rationale": n.get("override_rationale"),
                "due_date": due_date,
                "sort_order": int(n.get("sort_order") or 0),
                "color": n.get("color"),
                "binding": binding,
                "likely_failure_point": str(n.get("likely_failure_point") or ""),
                "recovery_rule": str(n.get("recovery_rule") or ""),
                "friction_level": str(n.get("friction_level") or "medium"),
                "scheduled_date": str(n.get("scheduled_date")) if n.get("scheduled_date") else None,
                "estimated_sprints": int(n.get("estimated_sprints") or 1),
                "telemetry": tel,
                "health": health,
                "child_count": len(children_by_parent.get(nid, [])),
                "created_at": n.get("created_at"),
                "updated_at": n.get("updated_at"),
            }
        )

    visible_id_set = {n["id"] for n in resolved_nodes}
    edges = [
        {
            "id": f"e_{n['parent_id']}_{n['id']}",
            "source": str(n["parent_id"]),
            "target": str(n["id"]),
        }
        for n in resolved_nodes
        if n.get("parent_id") and str(n["parent_id"]) in visible_id_set
    ]

    basis_pcts = pillar_pcts or milestone_pcts
    overall_pct = round(sum(basis_pcts) / len(basis_pcts), 1) if basis_pcts else 0.0

    return {
        "scope": scope,
        "currency": currency,
        "lens": lens,
        "available_lenses": AVAILABLE_LENSES,
        "nodes": resolved_nodes,
        "edges": edges,
        "summary": {
            "total_nodes": len(resolved_nodes),
            "counts_by_tier": counts_by_tier,
            "pillar_health_counts": pillar_health_counts,
            "overall_progress_pct": overall_pct,
            "completed_leaves": completed_leaves,
            "total_leaves": total_leaves,
            "active_pillar_count": active_pillar_count,
            "active_pillar_cap": ACTIVE_PILLAR_CAP,
            "maintenance_pillar_count": maintenance_pillar_count,
        },
        "computed_at": utc_now_iso(),
    }


def _save_single_node(
    *,
    payload: GoalNodeUpsert,
    ctx: AuthContext,
    nodes_by_id: dict[str, dict[str, Any]],
    allow_temp_ref_id: bool = False,
    ref_map: dict[str, str] | None = None,
) -> tuple[dict[str, Any], str | None]:
    now = utc_now_iso()
    pk = f"HH#{ctx.household_id}"

    raw_parent = payload.parent_id
    if raw_parent and ref_map and raw_parent in ref_map:
        resolved_parent_id: str | None = ref_map[raw_parent]
    else:
        resolved_parent_id = raw_parent

    temp_key: str | None = None
    existing: dict[str, Any] | None = None

    if payload.id:
        existing = nodes_by_id.get(payload.id)
        if existing:
            if not _can_access_node(existing, ctx):
                raise HTTPException(status_code=404, detail="Goal node not found")
            node_id = str(existing["id"])
        elif allow_temp_ref_id and not payload.id.startswith("gmn_"):
            temp_key = payload.id
            node_id = f"gmn_{uuid.uuid4().hex[:10]}"
        else:
            raise HTTPException(status_code=404, detail=f"Goal node '{payload.id}' not found")
    else:
        node_id = f"gmn_{uuid.uuid4().hex[:10]}"

    _validate_hierarchy_and_cycles(
        node_id=node_id,
        tier=payload.tier,
        parent_id=resolved_parent_id,
        nodes_by_id=nodes_by_id,
        ctx=ctx,
    )

    binding_dict = _normalize_binding(payload.binding)
    next_status = payload.status
    next_pillar_state: GoalPillarState = payload.pillar_state
    if payload.tier == "pillar":
        if next_pillar_state == "archived" or next_status == "archived":
            next_pillar_state = "archived"
            next_status = "archived"
        elif next_status == "paused" and "pillar_state" not in payload.model_fields_set:
            next_pillar_state = "maintenance"

    _enforce_porter_tradeoff_gate(
        node_id=node_id,
        title=payload.title,
        tier=payload.tier,
        next_pillar_state=next_pillar_state,
        next_status=next_status,
        visibility=payload.visibility,
        existing=existing,
        nodes_by_id=nodes_by_id,
        demote_pillar_id=payload.demote_pillar_id,
        override_rationale=payload.override_rationale,
        ctx=ctx,
        now=now,
    )

    inferred_indicator = payload.indicator_type or _effective_indicator_type(
        {"tier": payload.tier, "binding": binding_dict}
    )
    item: dict[str, Any] = {
        "pk": pk,
        "sk": f"GOALMAP#NODE#{node_id}",
        "id": node_id,
        "owner_id": str(existing["owner_id"]) if existing else ctx.user_id,
        "visibility": payload.visibility,
        "tier": payload.tier,
        "parent_id": resolved_parent_id,
        "title": payload.title,
        "description": payload.description,
        "status": next_status,
        "pillar_state": next_pillar_state,
        "indicator_type": inferred_indicator,
        "deferral_count": int(existing.get("deferral_count") or 0) if existing else 0,
        "last_progress_at": (
            now
            if next_status == "completed"
            else (existing.get("last_progress_at") if existing else now)
        ),
        "override_rationale": (
            payload.override_rationale
            if payload.override_rationale
            else (existing.get("override_rationale") if existing else None)
        ),
        "due_date": payload.due_date,
        "sort_order": payload.sort_order,
        "color": payload.color,
        "binding": binding_dict,
        "likely_failure_point": payload.likely_failure_point,
        "recovery_rule": payload.recovery_rule,
        "friction_level": payload.friction_level,
        "scheduled_date": payload.scheduled_date,
        "estimated_sprints": payload.estimated_sprints,
        "created_at": str(existing.get("created_at") or now) if existing else now,
        "updated_at": now,
    }
    saved = put_item(item)
    nodes_by_id[node_id] = saved
    if temp_key and ref_map is not None:
        ref_map[temp_key] = node_id
    return saved, temp_key


@router.get("/goal-map")
def get_goal_map(
    scope: Literal["household", "solo"] = "household",
    currency: CurrencyCode = "GBP",
    lens: GoalMapLens = "telemetry",
    include_archived: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Return the full live-resolved Goal Mind Map with telemetry rings and pillar health."""
    raw_nodes = query_prefix(f"HH#{ctx.household_id}", "GOALMAP#NODE#")
    return _resolve_graph(
        raw_nodes=raw_nodes,
        ctx=ctx,
        scope=scope,
        currency=currency,
        lens=lens,
        include_archived=include_archived,
    )


@router.post("/goal-map/nodes")
def upsert_goal_node(
    payload: GoalNodeUpsert,
    currency: CurrencyCode = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Create a new Goal Mind Map node or replace an existing node by `id`."""
    raw_nodes = query_prefix(f"HH#{ctx.household_id}", "GOALMAP#NODE#")
    nodes_by_id = {str(n["id"]): n for n in raw_nodes}
    saved, _ = _save_single_node(payload=payload, ctx=ctx, nodes_by_id=nodes_by_id)
    graph = _resolve_graph(
        raw_nodes=list(nodes_by_id.values()),
        ctx=ctx,
        scope="household",
        currency=currency,
        include_archived=True,
    )
    resolved = next((n for n in graph["nodes"] if n["id"] == saved["id"]), saved)
    return resolved


@router.post("/goal-map/nodes/batch")
def batch_upsert_goal_nodes(
    payload: GoalNodeBatchUpsert,
    currency: CurrencyCode = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Create or update 1-25 Goal Mind Map nodes in one call (supports temp parent refs)."""
    raw_nodes = query_prefix(f"HH#{ctx.household_id}", "GOALMAP#NODE#")
    nodes_by_id = {str(n["id"]): n for n in raw_nodes}
    ref_map: dict[str, str] = {}
    saved_ids: list[str] = []

    for node_payload in payload.nodes:
        saved, _ = _save_single_node(
            payload=node_payload,
            ctx=ctx,
            nodes_by_id=nodes_by_id,
            allow_temp_ref_id=True,
            ref_map=ref_map,
        )
        saved_ids.append(str(saved["id"]))

    graph = _resolve_graph(
        raw_nodes=list(nodes_by_id.values()),
        ctx=ctx,
        scope="household",
        currency=currency,
        include_archived=True,
    )
    resolved_by_id = {n["id"]: n for n in graph["nodes"]}
    resolved_nodes = [resolved_by_id[nid] for nid in saved_ids if nid in resolved_by_id]
    return {
        "count": len(resolved_nodes),
        "nodes": resolved_nodes,
        "id_map": ref_map,
    }


@router.patch("/goal-map/nodes/{node_id}")
def patch_goal_node(
    node_id: str,
    payload: GoalNodePatch,
    currency: CurrencyCode = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Partially update a Goal Mind Map node (title, parent, status, visibility, binding)."""
    pk = f"HH#{ctx.household_id}"
    existing = get_item(pk, f"GOALMAP#NODE#{node_id}")
    if not existing or not _can_access_node(existing, ctx):
        raise HTTPException(status_code=404, detail="Goal node not found")

    raw_nodes = query_prefix(pk, "GOALMAP#NODE#")
    nodes_by_id = {str(n["id"]): n for n in raw_nodes}

    fields = payload.model_fields_set
    next_tier: GoalNodeTier = payload.tier or existing.get("tier", "leaf")
    next_parent_id = (
        payload.parent_id if "parent_id" in fields else existing.get("parent_id")
    )

    _validate_hierarchy_and_cycles(
        node_id=node_id,
        tier=next_tier,
        parent_id=next_parent_id,
        nodes_by_id=nodes_by_id,
        ctx=ctx,
    )

    now = utc_now_iso()
    updated = dict(existing)
    updated["tier"] = next_tier
    if "parent_id" in fields:
        updated["parent_id"] = payload.parent_id
    if "title" in fields and payload.title is not None:
        updated["title"] = payload.title
    if "description" in fields and payload.description is not None:
        updated["description"] = payload.description
    if "visibility" in fields and payload.visibility is not None:
        updated["visibility"] = payload.visibility

    # Sync status & pillar_state cleanly before Porter Trade-Off Gate check
    prev_status = str(existing.get("status") or "active")
    next_status = (
        payload.status if ("status" in fields and payload.status is not None) else prev_status
    )
    next_pillar_state = _effective_pillar_state(existing)
    if "pillar_state" in fields and payload.pillar_state is not None:
        next_pillar_state = payload.pillar_state
        if next_pillar_state == "archived":
            next_status = "archived"
        elif prev_status == "archived" and "status" not in fields:
            next_status = "active"
    elif "status" in fields and payload.status is not None:
        if payload.status == "archived":
            next_pillar_state = "archived"
        elif payload.status == "paused" and next_tier == "pillar":
            next_pillar_state = "maintenance"
        elif prev_status == "archived" and payload.status == "active" and next_tier == "pillar":
            next_pillar_state = "active"

    _enforce_porter_tradeoff_gate(
        node_id=node_id,
        title=str(updated.get("title") or ""),
        tier=next_tier,
        next_pillar_state=next_pillar_state,
        next_status=next_status,
        visibility=str(updated.get("visibility") or "solo"),
        existing=existing,
        nodes_by_id=nodes_by_id,
        demote_pillar_id=payload.demote_pillar_id,
        override_rationale=payload.override_rationale,
        ctx=ctx,
        now=now,
    )

    updated["status"] = next_status
    updated["pillar_state"] = next_pillar_state
    if payload.override_rationale:
        updated["override_rationale"] = payload.override_rationale

    # Track deferrals (pushed due_date or paused active node) and progress timestamp
    deferral_count = int(existing.get("deferral_count") or 0)
    prev_due = str(existing.get("due_date") or "")
    if "due_date" in fields:
        updated["due_date"] = payload.due_date
        if payload.due_date and prev_due and payload.due_date > prev_due:
            deferral_count += 1
    if "status" in fields and payload.status == "paused" and prev_status == "active":
        deferral_count += 1
    updated["deferral_count"] = deferral_count
    if next_status == "completed" and prev_status != "completed":
        updated["last_progress_at"] = now

    if "indicator_type" in fields and payload.indicator_type is not None:
        updated["indicator_type"] = payload.indicator_type
    if "sort_order" in fields and payload.sort_order is not None:
        updated["sort_order"] = payload.sort_order
    if "color" in fields:
        updated["color"] = payload.color
    if "binding" in fields:
        updated["binding"] = _normalize_binding(payload.binding)
    if "likely_failure_point" in fields and payload.likely_failure_point is not None:
        updated["likely_failure_point"] = payload.likely_failure_point
    if "recovery_rule" in fields and payload.recovery_rule is not None:
        updated["recovery_rule"] = payload.recovery_rule
    if "friction_level" in fields and payload.friction_level is not None:
        updated["friction_level"] = payload.friction_level
    if "scheduled_date" in fields:
        updated["scheduled_date"] = payload.scheduled_date
    if "estimated_sprints" in fields and payload.estimated_sprints is not None:
        updated["estimated_sprints"] = payload.estimated_sprints
    updated["updated_at"] = now

    saved = put_item(updated)
    nodes_by_id[node_id] = saved
    graph = _resolve_graph(
        raw_nodes=list(nodes_by_id.values()),
        ctx=ctx,
        scope="household",
        currency=currency,
        include_archived=True,
    )
    return next((n for n in graph["nodes"] if n["id"] == node_id), saved)


@router.delete("/goal-map/nodes/{node_id}")
def delete_goal_node(
    node_id: str,
    cascade: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Delete a Goal Mind Map node; returns 409 when children exist unless `cascade=true`."""
    pk = f"HH#{ctx.household_id}"
    existing = get_item(pk, f"GOALMAP#NODE#{node_id}")
    if not existing or not _can_access_node(existing, ctx):
        raise HTTPException(status_code=404, detail="Goal node not found")

    all_nodes = query_prefix(pk, "GOALMAP#NODE#")
    children_map: dict[str, list[dict[str, Any]]] = {}
    for n in all_nodes:
        pid = str(n.get("parent_id") or "")
        if pid:
            children_map.setdefault(pid, []).append(n)

    direct_children = children_map.get(node_id, [])
    if direct_children and not cascade:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Node has {len(direct_children)} child node(s). "
                "Pass cascade=true to delete this node and its descendants."
            ),
        )

    # Collect full subtree via BFS
    to_delete: list[dict[str, Any]] = [existing]
    queue: list[str] = [node_id]
    seen: set[str] = {node_id}
    while queue:
        curr = queue.pop(0)
        for child in children_map.get(curr, []):
            cid = str(child["id"])
            if cid in seen:
                continue
            if not _can_access_node(child, ctx):
                raise HTTPException(
                    status_code=409,
                    detail="Cannot cascade-delete subtree containing another member's solo node.",
                )
            seen.add(cid)
            to_delete.append(child)
            queue.append(cid)

    deleted_ids: list[str] = []
    for item in to_delete:
        delete_item(str(item["pk"]), str(item["sk"]))
        deleted_ids.append(str(item["id"]))

    return {
        "status": "deleted",
        "id": node_id,
        "deleted_ids": deleted_ids,
        "deleted_count": len(deleted_ids),
    }
