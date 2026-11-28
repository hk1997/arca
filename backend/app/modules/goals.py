import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import GoalContributionCreate, GoalCreate, GoalUpdate, utc_now_iso
from app.services.market import convert_amount

router = APIRouter(prefix="/api/v1", tags=["goals"])


@router.get("/goals")
def list_goals(ctx: AuthContext = Depends(get_auth_context)) -> list[dict[str, Any]]:
    items = query_prefix(f"HH#{ctx.household_id}", "GOAL#")
    return [i for i in items if i["sk"].count("#") == 1]


@router.post("/goals")
def create_goal(
    payload: GoalCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    goal_id = f"goal_{uuid.uuid4().hex[:8]}"
    target_gbp = convert_amount(payload.target_amount, payload.currency, "GBP")
    current_gbp = convert_amount(payload.current_amount, payload.currency, "GBP")
    monthly_gbp = convert_amount(payload.monthly_contribution, payload.currency, "GBP")
    now = utc_now_iso()

    return put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": f"GOAL#{goal_id}",
            "id": goal_id,
            "owner_id": ctx.user_id,
            "title": payload.title.strip(),
            "category": payload.category,
            "target_gbp": round(target_gbp, 2),
            "current_gbp": round(current_gbp, 2),
            "target_date": payload.target_date,
            "linked_label": payload.linked_label,
            "linked_account_ids": list(dict.fromkeys(payload.linked_account_ids)),
            "linked_portfolio_ids": list(dict.fromkeys(payload.linked_portfolio_ids)),
            "is_shared": payload.is_shared,
            "monthly_contribution_gbp": round(monthly_gbp, 2),
            "created_at": now,
            "updated_at": now,
        }
    )


@router.patch("/goals/{goal_id}")
def update_goal(
    goal_id: str,
    payload: GoalUpdate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    goal = get_item(f"HH#{ctx.household_id}", f"GOAL#{goal_id}")
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    curr = payload.currency or "GBP"
    if payload.title is not None:
        goal["title"] = payload.title.strip()
    if payload.category is not None:
        goal["category"] = payload.category.strip()
    if payload.target_amount is not None:
        goal["target_gbp"] = round(convert_amount(payload.target_amount, curr, "GBP"), 2)
    if payload.current_amount is not None:
        goal["current_gbp"] = round(convert_amount(payload.current_amount, curr, "GBP"), 2)
    if payload.target_date is not None:
        goal["target_date"] = payload.target_date
    if payload.linked_label is not None:
        goal["linked_label"] = payload.linked_label
    if payload.linked_account_ids is not None:
        goal["linked_account_ids"] = list(dict.fromkeys(payload.linked_account_ids))
    if payload.linked_portfolio_ids is not None:
        goal["linked_portfolio_ids"] = list(dict.fromkeys(payload.linked_portfolio_ids))
    if payload.is_shared is not None:
        goal["is_shared"] = payload.is_shared
    if payload.monthly_contribution is not None:
        goal["monthly_contribution_gbp"] = round(
            convert_amount(payload.monthly_contribution, curr, "GBP"), 2
        )
    goal["updated_at"] = utc_now_iso()
    return put_item(goal)


@router.post("/goals/{goal_id}/contributions")
def add_goal_contribution(
    goal_id: str,
    payload: GoalContributionCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    goal = get_item(f"HH#{ctx.household_id}", f"GOAL#{goal_id}")
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")

    amount_gbp = round(convert_amount(payload.amount, payload.currency, "GBP"), 2)
    contrib_id = f"c_{uuid.uuid4().hex[:8]}"
    contrib_date = payload.date or datetime.now(UTC).strftime("%Y-%m-%d")

    contrib = put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": f"GOAL#{goal_id}#CONTRIB#{contrib_date}#{contrib_id}",
            "id": contrib_id,
            "goal_id": goal_id,
            "contributor_id": ctx.user_id,
            "amount_gbp": amount_gbp,
            "note": payload.note,
            "date": contrib_date,
            "created_at": utc_now_iso(),
        }
    )

    goal["current_gbp"] = round(float(goal.get("current_gbp", 0.0)) + amount_gbp, 2)
    goal["updated_at"] = utc_now_iso()
    put_item(goal)

    return {"goal": goal, "contribution": contrib}


@router.delete("/goals/{goal_id}")
def delete_goal(
    goal_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    delete_item(f"HH#{ctx.household_id}", f"GOAL#{goal_id}")
    return {"status": "deleted", "id": goal_id}
