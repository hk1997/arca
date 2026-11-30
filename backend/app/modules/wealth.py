import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    AccountCreate,
    AccountTransactionCreate,
    AccountUpdate,
    TransferCreate,
    utc_now_iso,
)
from app.services.csv_parser import parse_bank_statement_csv
from app.services.market import (
    convert_amount,
    get_5y_daily_closes,
    get_commodity_prices_per_gram,
    get_fx_rates,
    get_live_quote,
)

router = APIRouter(prefix="/api/v1", tags=["wealth"])


def _reprice_commodity_account(
    acc: dict[str, Any],
    rates: dict[str, float],
    commodity_prices: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """If an account tracks physical gold/silver in grams, compute its live spot balance."""
    ctype = acc.get("commodity_type")
    grams = float(acc.get("weight_grams") or 0.0)
    if acc.get("account_class") != "gold" or not ctype or grams <= 0:
        return acc
    prices = commodity_prices or get_commodity_prices_per_gram(rates)
    info = prices.get(str(ctype))
    if not info:
        return acc
    curr = str(acc.get("currency", "GBP")).upper()
    unit_gbp = float(info["per_gram_gbp"])
    unit_curr = convert_amount(unit_gbp, "GBP", curr, rates)
    enriched = dict(acc)
    enriched["balance"] = round(grams * unit_curr, 2)
    enriched["live_unit_price"] = round(unit_curr, 2)
    enriched["day_change_pct"] = float(info.get("day_change_pct") or 0.0)
    return enriched


def compute_household_net_worth_gbp(
    household_id: str,
    owner_id: str | None = None,
) -> dict[str, float]:
    rates = get_fx_rates()
    accounts = query_prefix(f"HH#{household_id}", "ACC#")
    has_gold = any(
        a.get("account_class") == "gold" and float(a.get("weight_grams") or 0.0) > 0
        for a in accounts
    )
    commodity_prices = get_commodity_prices_per_gram(rates) if has_gold else None
    assets = 0.0
    liabilities = 0.0
    for raw_acc in accounts:
        if raw_acc.get("account_class") == "brokerage":
            continue
        if owner_id and raw_acc.get("owner_id") != owner_id:
            continue
        acc = _reprice_commodity_account(raw_acc, rates, commodity_prices)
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


@router.get("/commodities/prices")
def commodity_prices() -> dict[str, Any]:
    rates = get_fx_rates()
    return {"prices": get_commodity_prices_per_gram(rates), "updated_at": utc_now_iso()}


@router.get("/accounts")
def list_accounts(
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    items = query_prefix(f"HH#{ctx.household_id}", "ACC#")
    if scope == "solo":
        items = [i for i in items if i.get("owner_id") == ctx.user_id]
    has_gold = any(
        i.get("account_class") == "gold" and float(i.get("weight_grams") or 0.0) > 0 for i in items
    )
    if not has_gold:
        return items
    rates = get_fx_rates()
    c_prices = get_commodity_prices_per_gram(rates)
    return [_reprice_commodity_account(i, rates, c_prices) for i in items]


@router.post("/accounts")
def create_account(
    payload: AccountCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    acc_id = f"acc_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    item: dict[str, Any] = {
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
    if payload.commodity_type:
        item["commodity_type"] = payload.commodity_type
    if payload.weight_grams is not None:
        item["weight_grams"] = round(payload.weight_grams, 4)
    if payload.cost_basis is not None:
        item["cost_basis"] = round(payload.cost_basis, 2)

    if item["account_class"] == "gold" and item.get("commodity_type") and item.get("weight_grams"):
        rates = get_fx_rates()
        repriced = _reprice_commodity_account(item, rates)
        item["balance"] = repriced["balance"]
        saved = put_item(item)
        return _reprice_commodity_account(saved, rates)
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
    for field in (
        "name",
        "institution",
        "balance",
        "currency",
        "account_class",
        "commodity_type",
        "weight_grams",
        "cost_basis",
    ):
        val = getattr(payload, field)
        if val is not None:
            item[field] = val
    item["updated_at"] = utc_now_iso()
    if (
        item.get("account_class") == "gold"
        and item.get("commodity_type")
        and item.get("weight_grams")
    ):
        rates = get_fx_rates()
        repriced = _reprice_commodity_account(item, rates)
        item["balance"] = repriced["balance"]
        saved = put_item(item)
        return _reprice_commodity_account(saved, rates)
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
    return {**tx_item, "account_balance": acc["balance"]}


def _statement_dedup_key(date_str: str, raw_desc: str, amount: float, seq: int) -> str:
    raw = f"{date_str}|{raw_desc.strip().lower()}|{round(amount, 2):.2f}|{seq}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


@router.post("/accounts/{account_id}/import/csv")
async def import_account_statement_csv(
    account_id: str,
    file: UploadFile = File(...),
    apply_balance: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Import a bank statement CSV (e.g. HSBC Bonus Saver / Savings) into an account's ledger."""
    acc = get_item(f"HH#{ctx.household_id}", f"ACC#{account_id}")
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    raw_bytes = await file.read()
    acc_currency = str(acc.get("currency", "GBP"))
    parsed = parse_bank_statement_csv(
        raw_bytes.decode("utf-8", errors="ignore"),
        default_currency=acc_currency,
    )

    existing_txns = query_prefix(f"ACC#{account_id}", "TX#")
    seen_keys: set[str] = {
        str(t["dedup_key"]) for t in existing_txns if t.get("dedup_key")
    }
    # Also synthesize keys for older rows without dedup_key
    existing_counts: dict[str, int] = {}
    for t in existing_txns:
        if t.get("dedup_key"):
            continue
        desc_norm = str(t.get("description", "")).strip().lower()
        amt_val = float(t.get("amount", 0.0))
        base = f"{t.get('date', '')}|{desc_norm}|{round(amt_val, 2):.2f}"
        seq = existing_counts.get(base, 0)
        existing_counts[base] = seq + 1
        seen_keys.add(
            _statement_dedup_key(
                str(t.get("date", "")),
                str(t.get("description", "")),
                float(t.get("amount", 0.0)),
                seq,
            )
        )

    batch_counts: dict[str, int] = {}
    imported = 0
    skipped_duplicates = 0
    total_in = 0.0
    total_out = 0.0
    interest_earned = 0.0
    net_change = 0.0
    now = utc_now_iso()

    for row in parsed:
        base_sig = f"{row['date']}|{row['raw_description'].strip().lower()}|{row['amount']:.2f}"
        seq = batch_counts.get(base_sig, 0)
        batch_counts[base_sig] = seq + 1
        dk = _statement_dedup_key(row["date"], row["raw_description"], row["amount"], seq)
        if dk in seen_keys:
            skipped_duplicates += 1
            continue
        seen_keys.add(dk)

        tx_id = f"stmt_{dk}"
        put_item(
            {
                "pk": f"ACC#{account_id}",
                "sk": f"TX#{row['date']}#{tx_id}",
                "id": tx_id,
                "dedup_key": dk,
                "account_id": account_id,
                "date": row["date"],
                "amount": row["amount"],
                "transaction_type": row["transaction_type"],
                "category": row["category"],
                "description": row["description"],
                "raw_description": row["raw_description"],
                "created_at": now,
            }
        )
        imported += 1
        net_change += row["amount"]
        if row["amount"] >= 0:
            total_in += row["amount"]
        else:
            total_out += abs(row["amount"])
        if row["category"] == "Interest":
            interest_earned += row["amount"]

    if apply_balance and imported > 0:
        acc["balance"] = round(float(acc.get("balance", 0.0)) + net_change, 2)
        acc["updated_at"] = now
        put_item(acc)
    elif imported > 0:
        acc["updated_at"] = now
        put_item(acc)

    return {
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "total_in": round(total_in, 2),
        "total_out": round(total_out, 2),
        "interest_earned": round(interest_earned, 2),
        "net_change": round(net_change, 2),
        "balance": round(float(acc.get("balance", 0.0)), 2),
    }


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


@router.post("/net-worth/backfill")
def backfill_net_worth_history(
    months: int = 12,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Reconstruct monthly historical net worth snapshots from actual 1Y equity closes + accounts.

    Never overwrites existing real nightly snapshots captured by EventBridge.
    """
    rates = get_fx_rates()
    accounts = query_prefix(f"HH#{ctx.household_id}", "ACC#")
    has_gold = any(
        a.get("account_class") == "gold" and float(a.get("weight_grams") or 0.0) > 0
        for a in accounts
    )
    commodity_prices = get_commodity_prices_per_gram(rates) if has_gold else None

    non_eq_assets_gbp = 0.0
    liabilities_gbp = 0.0
    for raw_acc in accounts:
        if raw_acc.get("account_class") == "brokerage":
            continue
        acc = _reprice_commodity_account(raw_acc, rates, commodity_prices)
        bal_gbp = convert_amount(
            float(acc.get("balance", 0.0)),
            str(acc.get("currency", "GBP")),
            "GBP",
            rates,
        )
        if acc.get("classification") == "liability":
            liabilities_gbp += bal_gbp
        else:
            non_eq_assets_gbp += bal_gbp

    ports = [
        p
        for p in query_prefix(f"HH#{ctx.household_id}", "PORT#")
        if str(p.get("sk", "")).count("#") == 1
    ]
    all_holdings: list[dict[str, Any]] = []
    unique_tickers: set[str] = set()
    for port in ports:
        for h in query_prefix(f"PORT#{port['id']}", "HOLDING#"):
            tk = str(h.get("ticker") or "").upper()
            if tk and float(h.get("shares") or 0.0) > 0:
                all_holdings.append(h)
                unique_tickers.add(tk)

    hist_by_ticker: dict[str, list[tuple[str, float]]] = {}
    if unique_tickers:
        with ThreadPoolExecutor(max_workers=min(10, len(unique_tickers))) as pool:
            futs = {tk: pool.submit(get_5y_daily_closes, tk) for tk in unique_tickers}
            for tk, fut in futs.items():
                series_map = fut.result()
                if series_map:
                    hist_by_ticker[tk] = sorted(series_map.items())

    existing_dates = {
        str(s.get("date")) for s in query_prefix(f"HH#{ctx.household_id}", "SNAP#") if s.get("date")
    }

    now_dt = datetime.now(UTC)
    target_months = max(3, min(months, 24))
    created = 0
    now_iso = utc_now_iso()

    for m_back in range(target_months, 0, -1):
        # Compute 1st-of-month date `m_back` months ago
        year = now_dt.year
        month = now_dt.month - m_back
        while month <= 0:
            month += 12
            year -= 1
        snap_date = f"{year:04d}-{month:02d}-01"
        if snap_date in existing_dates:
            continue

        eq_gbp = 0.0
        for h in all_holdings:
            tk = str(h.get("ticker") or "").upper()
            shares = float(h.get("shares") or 0.0)
            curr = str(h.get("currency") or "USD")
            series = hist_by_ticker.get(tk) or []
            px = float(h.get("avg_cost") or 0.0)
            for dt_str, close_px in series:
                if dt_str <= snap_date:
                    px = close_px
                else:
                    break
            eq_gbp += convert_amount(shares * px, curr, "GBP", rates)

        tot_assets = round(non_eq_assets_gbp + eq_gbp, 2)
        tot_liab = round(liabilities_gbp, 2)
        put_item(
            {
                "pk": f"HH#{ctx.household_id}",
                "sk": f"SNAP#{snap_date}",
                "date": snap_date,
                "total_assets_gbp": tot_assets,
                "total_liabilities_gbp": tot_liab,
                "net_worth_gbp": round(tot_assets - tot_liab, 2),
                "source": "backfill",
                "updated_at": now_iso,
            }
        )
        created += 1

    return {"created_snapshots": created, "months_requested": target_months}
