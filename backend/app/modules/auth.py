import secrets
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import get_item, put_item
from app.deps import AuthContext, get_auth_context
from app.models import JoinHouseholdRequest, UpdateProfileRequest, utc_now_iso

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.get("/me")
def get_me(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
    hh = get_item(f"HH#{ctx.household_id}", "META") or {}
    return {
        "user_id": ctx.user_id,
        "email": ctx.email,
        "name": ctx.name,
        "household_id": ctx.household_id,
        "default_currency": ctx.default_currency,
        "members": hh.get("members", []),
    }


@router.patch("/me")
def update_me(
    payload: UpdateProfileRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    profile = get_item(f"USER#{ctx.user_id}", "PROFILE") or {
        "pk": f"USER#{ctx.user_id}",
        "sk": "PROFILE",
        "user_id": ctx.user_id,
        "email": ctx.email,
        "household_id": ctx.household_id,
    }
    if payload.name is not None:
        profile["name"] = payload.name.strip()
    if payload.default_currency is not None:
        profile["default_currency"] = payload.default_currency
    profile["updated_at"] = utc_now_iso()
    put_item(profile)
    return {
        "user_id": ctx.user_id,
        "email": profile["email"],
        "name": profile.get("name", ctx.name),
        "household_id": ctx.household_id,
        "default_currency": profile.get("default_currency", "GBP"),
    }


@router.post("/household/invite")
def create_household_invite(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
    code = secrets.token_hex(4).upper()
    ttl = int(time.time()) + 86400 * 7
    put_item(
        {
            "pk": f"INVITE#{code}",
            "sk": "META",
            "invite_code": code,
            "household_id": ctx.household_id,
            "created_by": ctx.user_id,
            "ttl": ttl,
            "created_at": utc_now_iso(),
        }
    )
    return {"invite_code": code, "expires_in_days": 7}


@router.post("/household/join")
def join_household(
    payload: JoinHouseholdRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    code = payload.invite_code.strip().upper()
    invite = get_item(f"INVITE#{code}", "META")
    if not invite or int(invite.get("ttl", 0)) < int(time.time()):
        raise HTTPException(status_code=404, detail="Invalid or expired invite code")

    target_hh_id = str(invite["household_id"])
    hh = get_item(f"HH#{target_hh_id}", "META")
    if not hh:
        raise HTTPException(status_code=404, detail="Target household not found")

    members: list[dict[str, Any]] = list(hh.get("members", []))
    if not any(m.get("user_id") == ctx.user_id for m in members):
        members.append({"user_id": ctx.user_id, "email": ctx.email, "name": ctx.name})
        hh["members"] = members
        put_item(hh)

    profile = get_item(f"USER#{ctx.user_id}", "PROFILE")
    if profile:
        profile["household_id"] = target_hh_id
        profile["updated_at"] = utc_now_iso()
        put_item(profile)

    return {"household_id": target_hh_id, "members": members}
