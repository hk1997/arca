import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context, hash_api_key, invalidate_profile_cache
from app.models import ApiKeyCreate, JoinHouseholdRequest, UpdateProfileRequest, utc_now_iso
from app.modules.automations import get_latest_digest, list_automations
from app.modules.brain import get_brain_briefing
from app.modules.expenses import get_budget, list_category_rules, list_expenses
from app.modules.goals import list_goals
from app.modules.portfolio import unified_portfolio
from app.modules.wealth import list_accounts
from app.services.market import convert_amount, get_commodity_prices_per_gram, get_fx_rates

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.get("/bootstrap")
def get_bootstrap(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
    """Single-request initial sync payload (parallelized in-process, zero extra Lambda bursts)."""
    with ThreadPoolExecutor(max_workers=10) as pool:
        f_me = pool.submit(get_me, ctx)
        f_rates = pool.submit(get_fx_rates)
        f_accounts = pool.submit(list_accounts, "household", ctx)
        f_expenses = pool.submit(list_expenses, None, "household", ctx)
        f_rules = pool.submit(list_category_rules, ctx)
        f_unified = pool.submit(unified_portfolio, "GBP", "household", ctx)
        f_goals = pool.submit(list_goals, ctx)
        f_automations = pool.submit(list_automations, ctx)
        f_budget = pool.submit(get_budget, ctx)
        f_digest = pool.submit(get_latest_digest, ctx)
        f_snaps = pool.submit(query_prefix, f"HH#{ctx.household_id}", "SNAP#")
        f_brain = pool.submit(get_brain_briefing, "household", ctx)

        me = f_me.result()
        rates = f_rates.result()
        f_commodities = pool.submit(get_commodity_prices_per_gram, rates)
        accounts = f_accounts.result()
        expenses = f_expenses.result()
        rules = f_rules.result()
        unified = f_unified.result()
        goals = f_goals.result()
        automations = f_automations.result()
        budget = f_budget.result()
        latest_digest = f_digest.result()
        snaps = f_snaps.result()
        brain_briefing = f_brain.result()
        commodities = f_commodities.result()

    # Reuse already-fetched live equity valuation + accounts for today's net-worth point
    assets_gbp = float(unified.get("total_value", 0.0))
    liabilities_gbp = 0.0
    for acc in accounts:
        if acc.get("account_class") == "brokerage":
            continue
        bal_gbp = convert_amount(
            float(acc.get("balance", 0.0)),
            str(acc.get("currency", "GBP")),
            "GBP",
            rates,
        )
        if acc.get("classification") == "liability":
            liabilities_gbp += bal_gbp
        else:
            assets_gbp += bal_gbp

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    live_point = {
        "date": today,
        "total_assets_gbp": round(assets_gbp, 2),
        "total_liabilities_gbp": round(liabilities_gbp, 2),
        "net_worth_gbp": round(assets_gbp - liabilities_gbp, 2),
    }
    if snaps and snaps[-1].get("date") == today:
        snaps[-1] = live_point
    else:
        snaps.append(live_point)

    return {
        "me": me,
        "fx": {"base": "GBP", "rates": rates},
        "commodity_prices": commodities,
        "accounts": accounts,
        "expenses": expenses,
        "rules": rules,
        "unified": unified,
        "goals": goals,
        "automations": automations,
        "net_worth_history": snaps,
        "budget": budget,
        "latest_digest": latest_digest,
        "brain_briefing": brain_briefing,
    }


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
    invalidate_profile_cache(ctx.user_id)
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
        invalidate_profile_cache(ctx.user_id)

    return {"household_id": target_hh_id, "members": members}


@router.get("/api-keys")
def list_api_keys(ctx: AuthContext = Depends(get_auth_context)) -> list[dict[str, Any]]:
    items = query_prefix(f"USER#{ctx.user_id}", "APIKEY#")
    return [
        {
            "id": str(i.get("id", "")),
            "name": str(i.get("name", "API Key")),
            "prefix": str(i.get("prefix", "arca_...")),
            "created_at": str(i.get("created_at", "")),
        }
        for i in items
    ]


@router.post("/api-keys")
def create_api_key(
    payload: ApiKeyCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    raw_key = f"arca_{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_id = f"key_{secrets.token_hex(6)}"
    prefix = raw_key[:13] + "..."
    now = utc_now_iso()

    put_item(
        {
            "pk": f"APIKEY#{key_hash}",
            "sk": "META",
            "id": key_id,
            "user_id": ctx.user_id,
            "email": ctx.email,
            "household_id": ctx.household_id,
            "name": payload.name.strip(),
            "prefix": prefix,
            "revoked": False,
            "created_at": now,
        }
    )
    put_item(
        {
            "pk": f"USER#{ctx.user_id}",
            "sk": f"APIKEY#{key_id}",
            "id": key_id,
            "key_hash": key_hash,
            "name": payload.name.strip(),
            "prefix": prefix,
            "created_at": now,
        }
    )
    return {
        "id": key_id,
        "name": payload.name.strip(),
        "prefix": prefix,
        "api_key": raw_key,
        "created_at": now,
    }


@router.delete("/api-keys/{key_id}")
def revoke_api_key(
    key_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    rec = get_item(f"USER#{ctx.user_id}", f"APIKEY#{key_id}")
    if not rec:
        raise HTTPException(status_code=404, detail="API key not found")
    key_hash = str(rec.get("key_hash", ""))
    if key_hash:
        delete_item(f"APIKEY#{key_hash}", "META")
    delete_item(f"USER#{ctx.user_id}", f"APIKEY#{key_id}")
    return {"status": "revoked", "id": key_id}
