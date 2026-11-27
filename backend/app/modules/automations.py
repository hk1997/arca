from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import AutomationToggle, utc_now_iso
from app.modules.wealth import capture_snapshot_for_household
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
]


def _ensure_automations(household_id: str) -> list[dict[str, Any]]:
    existing = query_prefix(f"HH#{household_id}", "AUTO#")
    if existing:
        return existing
    saved: list[dict[str, Any]] = []
    for item in DEFAULT_AUTOMATIONS:
        saved.append(put_item({"pk": f"HH#{household_id}", "sk": f"AUTO#{item['id']}", **item}))
    return saved


@router.get("/automations")
def list_automations(ctx: AuthContext = Depends(get_auth_context)) -> list[dict[str, Any]]:
    return _ensure_automations(ctx.household_id)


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

    item["enabled"] = True
    item["last_run"] = utc_now_iso()
    put_item(item)
    return {"automation": item, "result": result}
