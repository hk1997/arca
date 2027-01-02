from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import AutomationToggle, utc_now_iso
from app.modules.goal_strategy import run_weekly_orphan_sweep_for_household
from app.modules.trackers import sync_wisdomhatch_for_household
from app.modules.wealth import capture_snapshot_for_household, compute_household_net_worth_gbp
from app.services.market import get_fx_rates

router = APIRouter(prefix="/api/v1", tags=["automations"])

DEFAULT_AUTOMATIONS: list[dict[str, Any]] = [
    {
        "id": "nightly_snapshot",
        "name": "Nightly Net Worth Snapshot",
        "schedule": "Daily · 23:59 UTC",
        "description": "Captures accounts & net worth into DynamoDB time-series.",
        "enabled": True,
        "last_run": "Never",
    },
    {
        "id": "fx_quote_cache",
        "name": "Live FX & Quote Cache",
        "schedule": "On-demand · 15m TTL",
        "description": "Refreshes GBP/USD/INR FX rates in DynamoDB TTL cache.",
        "enabled": True,
        "last_run": "Active",
    },
    {
        "id": "monthly_digest",
        "name": "Monthly Wealth & Spend Digest",
        "schedule": "1st of month · 09:00 UTC",
        "description": "Summarizes monthly household spend, savings, and net worth delta.",
        "enabled": True,
        "last_run": "Scheduled",
    },
    {
        "id": "wisdomhatch_sync",
        "name": "Wisdom Hatch Portfolio Tracker",
        "schedule": "Daily · 07:00 UTC",
        "description": "Syncs Akshat US Portfolio & Smart SIP tables and logs allocation diffs.",
        "enabled": True,
        "last_run": "Never",
    },
    {
        "id": "weekly_orphan_sweep",
        "name": "Weekly Orphan Work Sweep",
        "schedule": "Weekly · Sun 18:00 UTC",
        "description": (
            "Scans open Second Brain todos unlinked to any Goal Mind Map branch "
            "for strategic pruning."
        ),
        "enabled": True,
        "last_run": "Never",
    },
]


def _ensure_automations(household_id: str) -> list[dict[str, Any]]:
    existing = query_prefix(f"HH#{household_id}", "AUTO#")
    existing_ids = {str(item.get("id") or "") for item in existing}
    saved = list(existing)
    for item in DEFAULT_AUTOMATIONS:
        if item["id"] not in existing_ids:
            saved.append(put_item({"pk": f"HH#{household_id}", "sk": f"AUTO#{item['id']}", **item}))
    return saved


def generate_monthly_digest(household_id: str) -> dict[str, Any]:
    """Generate and persist a structured wealth & spend digest for the household."""
    nw = compute_household_net_worth_gbp(household_id)
    expenses = query_prefix(f"HH#{household_id}", "EXP#")
    months = sorted({str(e.get("month", "")) for e in expenses if e.get("month")})
    latest_month = months[-1] if months else utc_now_iso()[:7]
    prev_month = months[-2] if len(months) >= 2 else None

    curr_spend = 0.0
    prev_spend = 0.0
    joint_spend = 0.0
    cat_totals: dict[str, float] = defaultdict(float)
    for e in expenses:
        m = str(e.get("month", ""))
        amt = float(e.get("amount_gbp", e.get("amount", 0.0)))
        if m == latest_month:
            curr_spend += amt
            if e.get("is_joint"):
                joint_spend += amt
            cat_totals[str(e.get("category") or "Other")] += amt
        elif prev_month and m == prev_month:
            prev_spend += amt

    mom_pct = (
        round(((curr_spend - prev_spend) / prev_spend) * 100, 1)
        if prev_month and prev_spend > 0
        else None
    )
    top_cats = [
        {"category": k, "amount_gbp": round(v, 2)}
        for k, v in sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)[:4]
    ]

    goals = [
        g
        for g in query_prefix(f"HH#{household_id}", "GOAL#")
        if str(g.get("sk", "")).count("#") == 1
    ]
    now = utc_now_iso()
    digest = {
        "month": latest_month,
        "prev_month": prev_month,
        "spend_gbp": round(curr_spend, 2),
        "prev_spend_gbp": round(prev_spend, 2),
        "spend_mom_pct": mom_pct,
        "joint_spend_gbp": round(joint_spend, 2),
        "top_categories": top_cats,
        "net_worth_gbp": nw["net_worth_gbp"],
        "total_assets_gbp": nw["total_assets_gbp"],
        "total_liabilities_gbp": nw["total_liabilities_gbp"],
        "goals_count": len(goals),
        "generated_at": now,
    }
    put_item({"pk": f"HH#{household_id}", "sk": "DIGEST#LATEST", **digest})
    put_item({"pk": f"HH#{household_id}", "sk": f"DIGEST#{latest_month}", **digest})
    return digest


@router.get("/automations")
def list_automations(ctx: AuthContext = Depends(get_auth_context)) -> list[dict[str, Any]]:
    return _ensure_automations(ctx.household_id)


@router.get("/digests/latest")
def get_latest_digest(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
    item = get_item(f"HH#{ctx.household_id}", "DIGEST#LATEST")
    if not item:
        return {"has_digest": False}
    return {"has_digest": True, **item}


@router.patch("/automations/{automation_id}")
def toggle_automation(
    automation_id: str,
    payload: AutomationToggle,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    _ensure_automations(ctx.household_id)
    item = get_item(f"HH#{ctx.household_id}", f"AUTO#{automation_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Automation not found")
    item["enabled"] = payload.enabled
    item["updated_at"] = utc_now_iso()
    return put_item(item)


@router.post("/automations/{automation_id}/run")
def run_automation(
    automation_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    _ensure_automations(ctx.household_id)
    item = get_item(f"HH#{ctx.household_id}", f"AUTO#{automation_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Automation not found")

    result: dict[str, Any] = {}
    if automation_id == "nightly_snapshot":
        result = capture_snapshot_for_household(ctx.household_id)
    elif automation_id == "fx_quote_cache":
        result = {"rates": get_fx_rates()}
    elif automation_id == "monthly_digest":
        result = generate_monthly_digest(ctx.household_id)
    elif automation_id == "wisdomhatch_sync":
        result = sync_wisdomhatch_for_household(ctx.household_id)
    elif automation_id == "weekly_orphan_sweep":
        result = run_weekly_orphan_sweep_for_household(ctx.household_id, ctx=ctx)

    item["enabled"] = True
    item["last_run"] = utc_now_iso()
    put_item(item)
    return {"automation": item, "result": result}
