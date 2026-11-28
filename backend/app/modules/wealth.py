import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    AccountCreate,
    AccountTransactionCreate,
    AccountUpdate,
    TransferCreate,
    utc_now_iso,
)
from app.services.market import convert_amount, get_fx_rates, get_live_quote

router = APIRouter(prefix="/api/v1", tags=["wealth"])


def compute_household_net_worth_gbp(
    household_id: str,
    owner_id: str | None = None,
) -> dict[str, float]:
    rates = get_fx_rates()
    accounts = query_prefix(f"HH#{household_id}", "ACC#")
    assets = 0.0
    liabilities = 0.0
    for acc in accounts:
        if acc.get("account_class") == "brokerage":
            continue
        if owner_id and acc.get("owner_id") != owner_id:
            continue
        bal_gbp = convert_amount(
            float(acc.get("balance", 0.0)),
            str(acc.get("currency", "GBP")),
            "GBP",
            rates,
        )
        if acc.get("classification") == "liability":
            liabilities += bal_gbp
        else:
            assets += bal_gbp

    # Auto-include live Equity Portfolio valuations (no manually maintained brokerage duplicates)
    ports = [
        p
        for p in query_prefix(f"HH#{household_id}", "PORT#")
        if str(p.get("sk", "")).count("#") == 1
        and (not owner_id or p.get("owner_id") == owner_id)
    ]
    all_holdings: list[dict[str, Any]] = []
    unique_tickers: dict[str, float] = {}
    for port in ports:
        for h in query_prefix(f"PORT#{port['id']}", "HOLDING#"):
            tk = str(h.get("ticker") or "").upper()
            shares = float(h.get("shares") or 0.0)
            avg_cost = float(h.get("avg_cost") or 0.0)
            if shares <= 0 or not tk:
                continue
            all_holdings.append(h)
            unique_tickers.setdefault(tk, avg_cost)

    quotes: dict[str, dict[str, Any]] = {}
    if unique_tickers:
        with ThreadPoolExecutor(max_workers=min(12, len(unique_tickers))) as pool:
            futures = {
                tk: pool.submit(get_live_quote, tk, fallback)
                for tk, fallback in unique_tickers.items()
            }
            for tk, fut in futures.items():
                quotes[tk] = fut.result()

    for h in all_holdings:
        tk = str(h.get("ticker") or "").upper()
        shares = float(h.get("shares") or 0.0)
        avg_cost = float(h.get("avg_cost") or 0.0)
        q = quotes.get(tk) or {"price": avg_cost, "currency": "USD"}
        px = float(q.get("price") or avg_cost)
        h_curr = str(h.get("currency") or q.get("currency") or "USD")
        assets += convert_amount(shares * px, h_curr, "GBP", rates)

    return {
        "total_assets_gbp": round(assets, 2),
        "total_liabilities_gbp": round(liabilities, 2),
        "net_worth_gbp": round(assets - liabilities, 2),
    }


def capture_snapshot_for_household(
    household_id: str,
    date_str: str | None = None,
) -> dict[str, Any]:
    day = date_str or datetime.now(UTC).strftime("%Y-%m-%d")
    totals = compute_household_net_worth_gbp(household_id)
    item = {
        "pk": f"HH#{household_id}",
        "sk": f"SNAP#{day}",
        "date": day,
        **totals,
        "updated_at": utc_now_iso(),
    }
    return put_item(item)


@router.get("/fx")
def fx_rates() -> dict[str, Any]:
    return {"base": "GBP", "rates": get_fx_rates()}


@router.get("/accounts")
def list_accounts(
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    items = query_prefix(f"HH#{ctx.household_id}", "ACC#")
    if scope == "solo":
        items = [i for i in items if i.get("owner_id") == ctx.user_id]
    return items


@router.post("/accounts")
def create_account(
    payload: AccountCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    acc_id = f"acc_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    item = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"ACC#{acc_id}",
        "id": acc_id,
        "owner_id": ctx.user_id,
        "name": payload.name.strip(),
        "institution": payload.institution.strip(),
        "classification": payload.classification,
        "account_class": payload.account_class,
        "balance": payload.balance,
        "currency": payload.currency,
        "created_at": now,
        "updated_at": now,
    }
    return put_item(item)


@router.patch("/accounts/{account_id}")
def update_account(
    account_id: str,
    payload: AccountUpdate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    item = get_item(f"HH#{ctx.household_id}", f"ACC#{account_id}")
    if not item:
        raise HTTPException(status_code=404, detail="Account not found")
    for field in ("name", "institution", "balance", "currency", "account_class"):
        val = getattr(payload, field)
        if val is not None:
            item[field] = val
    item["updated_at"] = utc_now_iso()
    return put_item(item)


@router.delete("/accounts/{account_id}")
def remove_account(
    account_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    delete_item(f"HH#{ctx.household_id}", f"ACC#{account_id}")
    return {"status": "deleted", "id": account_id}


@router.get("/accounts/{account_id}/transactions")
def list_account_transactions(
    account_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    acc = get_item(f"HH#{ctx.household_id}", f"ACC#{account_id}")
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    return query_prefix(f"ACC#{account_id}", "TX#", scan_index_forward=False)


@router.post("/accounts/{account_id}/transactions")
def add_account_transaction(
    account_id: str,
    payload: AccountTransactionCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    acc = get_item(f"HH#{ctx.household_id}", f"ACC#{account_id}")
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    tx_id = f"tx_{uuid.uuid4().hex[:10]}"
    tx_date = payload.date or datetime.now(UTC).strftime("%Y-%m-%d")
    signed_amount = (
        abs(payload.amount)
        if payload.transaction_type in ("income", "transfer_in")
        else -abs(payload.amount)
    )
    tx_item = {
        "pk": f"ACC#{account_id}",
        "sk": f"TX#{tx_date}#{tx_id}",
        "id": tx_id,
        "account_id": account_id,
        "date": tx_date,
        "amount": signed_amount,
        "transaction_type": payload.transaction_type,
        "category": payload.category,
        "description": payload.description,
        "created_at": utc_now_iso(),
    }
    put_item(tx_item)

    acc["balance"] = round(float(acc.get("balance", 0.0)) + signed_amount, 2)
    acc["updated_at"] = utc_now_iso()
    put_item(acc)
    return tx_item


@router.post("/accounts/transfer")
def transfer_between_accounts(
    payload: TransferCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    if payload.from_account_id == payload.to_account_id:
        raise HTTPException(status_code=400, detail="Source and destination accounts must differ")

    from_acc = get_item(f"HH#{ctx.household_id}", f"ACC#{payload.from_account_id}")
    to_acc = get_item(f"HH#{ctx.household_id}", f"ACC#{payload.to_account_id}")
    if not from_acc or not to_acc:
        raise HTTPException(status_code=404, detail="Account not found")

    rates = get_fx_rates()
    debit = convert_amount(payload.amount, payload.currency, str(from_acc["currency"]), rates)
    credit = convert_amount(payload.amount, payload.currency, str(to_acc["currency"]), rates)
    tx_date = payload.date or datetime.now(UTC).strftime("%Y-%m-%d")
    now = utc_now_iso()
    pair_id = uuid.uuid4().hex[:10]

    out_tx = put_item(
        {
            "pk": f"ACC#{payload.from_account_id}",
            "sk": f"TX#{tx_date}#out_{pair_id}",
            "id": f"out_{pair_id}",
            "account_id": payload.from_account_id,
            "date": tx_date,
            "amount": -debit,
            "transaction_type": "transfer_out",
            "category": "Transfer",
            "description": payload.note or f"Transfer to {to_acc['name']}",
            "created_at": now,
        }
    )
    in_tx = put_item(
        {
            "pk": f"ACC#{payload.to_account_id}",
            "sk": f"TX#{tx_date}#in_{pair_id}",
            "id": f"in_{pair_id}",
            "account_id": payload.to_account_id,
            "date": tx_date,
            "amount": credit,
            "transaction_type": "transfer_in",
            "category": "Transfer",
            "description": payload.note or f"Transfer from {from_acc['name']}",
            "created_at": now,
        }
    )

    from_acc["balance"] = round(float(from_acc.get("balance", 0.0)) - debit, 2)
    from_acc["updated_at"] = now
    delta_to = -credit if to_acc.get("classification") == "liability" else credit
    to_acc["balance"] = round(float(to_acc.get("balance", 0.0)) + delta_to, 2)
    to_acc["updated_at"] = now
    put_item(from_acc)
    put_item(to_acc)

    return {"from_account": from_acc, "to_account": to_acc, "out_tx": out_tx, "in_tx": in_tx}


@router.get("/net-worth/history")
def net_worth_history(
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    snaps = query_prefix(f"HH#{ctx.household_id}", "SNAP#")
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    live_hh = compute_household_net_worth_gbp(ctx.household_id)

    if scope == "solo":
        live_solo = compute_household_net_worth_gbp(ctx.household_id, owner_id=ctx.user_id)
        ratio = (
            live_solo["net_worth_gbp"] / live_hh["net_worth_gbp"]
            if live_hh["net_worth_gbp"] > 0
            else 1.0
        )
        scaled: list[dict[str, Any]] = []
        for s in snaps:
            if s.get("date") == today:
                continue
            scaled.append(
                {
                    "date": s.get("date"),
                    "total_assets_gbp": round(float(s.get("total_assets_gbp", 0.0)) * ratio, 2),
                    "total_liabilities_gbp": round(
                        float(s.get("total_liabilities_gbp", 0.0)) * ratio, 2
                    ),
                    "net_worth_gbp": round(float(s.get("net_worth_gbp", 0.0)) * ratio, 2),
                }
            )
        scaled.append({"date": today, **live_solo})
        return scaled

    live_point = {"date": today, **live_hh}
    if snaps and snaps[-1].get("date") == today:
        snaps[-1] = live_point
    else:
        snaps.append(live_point)
    return snaps
