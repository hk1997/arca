import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    HoldingUpsert,
    ManualTradeBulkRequest,
    ManualTradeCreate,
    PortfolioCreate,
    TradeDeleteRequest,
    TradeMoveRequest,
    utc_now_iso,
)
from app.services.analytics import compute_portfolio_analytics
from app.services.csv_parser import parse_broker_csv
from app.services.market import (
    convert_amount,
    get_fx_rates,
    get_indian_mf_quote,
    get_live_quote,
    is_indian_mf_holding,
)

router = APIRouter(prefix="/api/v1", tags=["portfolio"])


def _enrich_holdings(holdings: list[dict[str, Any]], target_currency: str) -> dict[str, Any]:
    rates = get_fx_rates()
    enriched: list[dict[str, Any]] = []
    total_value = 0.0
    total_cost = 0.0

    # Fetch live quotes concurrently once per unique ticker (avoids 30s Lambda timeout)
    unique_specs: dict[str, tuple[float, str, str]] = {}
    for h in holdings:
        tk = str(h["ticker"]).upper()
        if tk not in unique_specs:
            unique_specs[tk] = (
                float(h["avg_cost"]),
                str(h.get("name") or ""),
                str(h.get("currency") or ""),
            )

    def _quote_one(tk: str, spec: tuple[float, str, str]) -> dict[str, Any]:
        fallback, h_name, h_curr = spec
        if is_indian_mf_holding(tk, currency=h_curr, name=h_name):
            return get_indian_mf_quote(tk, fallback_price=fallback, name=h_name)
        return get_live_quote(tk, fallback)

    quotes: dict[str, dict[str, Any]] = {}
    if unique_specs:
        with ThreadPoolExecutor(max_workers=min(12, len(unique_specs))) as pool:
            futures = {
                tk: pool.submit(_quote_one, tk, spec)
                for tk, spec in unique_specs.items()
            }
            for tk, fut in futures.items():
                quotes[tk] = fut.result()

    for h in holdings:
        ticker = str(h["ticker"]).upper()
        shares = float(h["shares"])
        avg_cost = float(h["avg_cost"])
        quote = quotes.get(ticker) or get_live_quote(ticker, fallback_price=avg_cost)
        price = float(quote["price"] or avg_cost)
        h_curr = str(h.get("currency") or quote["currency"])

        val_target = convert_amount(shares * price, h_curr, target_currency, rates)
        cost_target = convert_amount(shares * avg_cost, h_curr, target_currency, rates)
        total_value += val_target
        total_cost += cost_target

        enriched.append(
            {
                "id": h.get("id", ticker),
                "portfolio_id": h.get("portfolio_id", ""),
                "ticker": ticker,
                "name": h.get("name", ticker),
                "market": h.get("market", "US"),
                "sector": h.get("sector", "Equity"),
                "shares": shares,
                "avg_cost": avg_cost,
                "price": price,
                "currency": h_curr,
                "day_change_pct": quote["day_change_pct"],
                "value": round(val_target, 2),
                "cost_basis": round(cost_target, 2),
                "unrealized_pnl": round(val_target - cost_target, 2),
                "unrealized_pnl_pct": round(((val_target - cost_target) / cost_target * 100), 2)
                if cost_target > 0
                else 0.0,
            }
        )

    for item in enriched:
        weight = (item["value"] / total_value * 100) if total_value > 0 else 0.0
        item["weight_pct"] = round(weight, 2)

    pnl = total_value - total_cost
    return {
        "currency": target_currency,
        "total_value": round(total_value, 2),
        "total_cost": round(total_cost, 2),
        "total_pnl": round(pnl, 2),
        "total_pnl_pct": round((pnl / total_cost * 100), 2) if total_cost > 0 else 0.0,
        "holdings": sorted(enriched, key=lambda x: x["value"], reverse=True),
    }


@router.get("/portfolios")
def list_portfolios(
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    items = query_prefix(f"HH#{ctx.household_id}", "PORT#")
    # Only return portfolio metadata items (not sub-holdings)
    portfolios = [i for i in items if i["sk"].count("#") == 1]
    if scope == "solo":
        portfolios = [p for p in portfolios if p.get("owner_id") == ctx.user_id]
    return portfolios


@router.post("/portfolios")
def create_portfolio(
    payload: PortfolioCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    port_id = f"port_{uuid.uuid4().hex[:8]}"
    now = utc_now_iso()
    return put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": f"PORT#{port_id}",
            "id": port_id,
            "owner_id": ctx.user_id,
            "name": payload.name.strip(),
            "broker": payload.broker.strip(),
            "realized_pnl_gbp": 0.0,
            "created_at": now,
            "updated_at": now,
        }
    )


@router.delete("/portfolios/{portfolio_id}")
def delete_portfolio(
    portfolio_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    delete_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    for h in query_prefix(f"PORT#{portfolio_id}", "HOLDING#"):
        delete_item(str(h["pk"]), str(h["sk"]))
    for tx in query_prefix(f"PORT#{portfolio_id}", "TX#"):
        delete_item(str(tx["pk"]), str(tx["sk"]))
    return {"status": "deleted", "id": portfolio_id}


@router.get("/portfolios/unified/trades")
def unified_portfolio_trades(
    portfolio_id: str = "all",
    currency: str = "GBP",
    scope: str = "household",
    action: str = "all",
    search: str = "",
    page: int = 1,
    page_size: int = 25,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Paginated ledger of BUY / SELL / Dividend trades across selected portfolios."""
    portfolios = list_portfolios(scope=scope, ctx=ctx)
    if portfolio_id != "all":
        portfolios = [p for p in portfolios if p["id"] == portfolio_id]

    rates = get_fx_rates()
    all_rows: list[dict[str, Any]] = []
    buy_count = 0
    sell_count = 0
    div_count = 0
    deposit_count = 0
    total_bought_gbp = 0.0
    total_sold_gbp = 0.0
    total_deposited_gbp = 0.0

    for port in portfolios:
        pid = str(port["id"])
        pname = str(port.get("name") or pid)
        for tx in query_prefix(f"PORT#{pid}", "TX#"):
            raw_act = str(tx.get("action") or "")
            low_act = raw_act.lower()
            if "split" in low_act:
                continue
            if "deposit" in low_act or "withdraw" in low_act:
                kind = "deposit"
            elif "sell" in low_act:
                kind = "sell"
            elif "dividend" in low_act:
                kind = "dividend"
            else:
                kind = "buy"

            sh = float(tx.get("shares") or 0.0)
            px = float(tx.get("price") or 0.0)
            tx_curr = str(tx.get("currency") or "USD")
            tot_raw = float(tx.get("total") or 0.0)
            if kind == "deposit":
                tot_gbp = convert_amount(abs(tot_raw), tx_curr, "GBP", rates)
            elif tot_raw > 0:
                tot_gbp = tot_raw
            else:
                tot_gbp = convert_amount(sh * px, tx_curr, "GBP", rates)
            res_gbp = float(tx.get("result") or 0.0)

            if kind == "buy":
                buy_count += 1
                total_bought_gbp += abs(tot_gbp)
            elif kind == "sell":
                sell_count += 1
                total_sold_gbp += abs(tot_gbp)
            elif kind == "deposit":
                deposit_count += 1
                if "withdraw" in low_act:
                    total_deposited_gbp -= abs(tot_gbp)
                else:
                    total_deposited_gbp += abs(tot_gbp)
            else:
                div_count += 1

            all_rows.append(
                {
                    "id": str(tx.get("id") or ""),
                    "date": str(tx.get("executed_at") or "")[:10],
                    "action": raw_act or kind.upper(),
                    "kind": kind,
                    "ticker": str(
                        tx.get("ticker") or ("CASH" if kind == "deposit" else "")
                    ).upper(),
                    "name": str(tx.get("name") or tx.get("ticker") or raw_act),
                    "portfolio_id": pid,
                    "portfolio_name": pname,
                    "shares": round(sh, 6),
                    "price": round(px, 4),
                    "price_currency": tx_curr,
                    "total": round(convert_amount(abs(tot_gbp), "GBP", currency, rates), 2),
                    "result": round(convert_amount(res_gbp, "GBP", currency, rates), 2),
                }
            )

    all_rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)

    act_filter = action.strip().lower()
    if act_filter in ("buy", "sell", "dividend", "deposit"):
        filtered = [r for r in all_rows if r["kind"] == act_filter]
    else:
        filtered = all_rows

    q = search.strip().lower()
    if q:
        filtered = [
            r
            for r in filtered
            if q in r["ticker"].lower()
            or q in r["name"].lower()
            or q in r["portfolio_name"].lower()
            or q in r["date"]
        ]

    clean_size = max(10, min(100, page_size))
    total = len(filtered)
    total_pages = max(1, (total + clean_size - 1) // clean_size)
    clean_page = max(1, min(page, total_pages))
    start = (clean_page - 1) * clean_size
    page_items = filtered[start : start + clean_size]

    return {
        "currency": currency,
        "page": clean_page,
        "page_size": clean_size,
        "total": total,
        "total_pages": total_pages,
        "summary": {
            "buy_count": buy_count,
            "sell_count": sell_count,
            "dividend_count": div_count,
            "deposit_count": deposit_count,
            "total_bought": round(convert_amount(total_bought_gbp, "GBP", currency, rates), 2),
            "total_sold": round(convert_amount(total_sold_gbp, "GBP", currency, rates), 2),
            "total_deposited": round(
                convert_amount(total_deposited_gbp, "GBP", currency, rates), 2
            ),
        },
        "items": page_items,
    }


@router.get("/portfolios/unified/analytics")
def unified_portfolio_analytics(
    portfolio_id: str = "all",
    currency: str = "GBP",
    scope: str = "household",
    horizon: str = "1y",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    portfolios = list_portfolios(scope=scope, ctx=ctx)
    if portfolio_id != "all":
        portfolios = [p for p in portfolios if p["id"] == portfolio_id]

    all_holdings: list[dict[str, Any]] = []
    all_txns: list[dict[str, Any]] = []
    port_name_by_id: dict[str, str] = {}
    legacy_realized_gbp = 0.0
    for port in portfolios:
        pid = str(port["id"])
        port_name_by_id[pid] = str(port.get("name") or pid)
        all_holdings.extend(query_prefix(f"PORT#{pid}", "HOLDING#"))
        port_txns = query_prefix(f"PORT#{pid}", "TX#")
        for t in port_txns:
            t.setdefault("portfolio_id", pid)
        all_txns.extend(port_txns)
        has_sell_tx = any("sell" in str(t.get("action", "")).lower() for t in port_txns)
        if not has_sell_tx:
            legacy_realized_gbp += float(port.get("realized_pnl_gbp") or 0.0)

    enriched = _enrich_holdings(all_holdings, currency)
    rates = get_fx_rates()
    clean_horizon = "all" if horizon.lower() == "all" else "1y"
    analytics = compute_portfolio_analytics(
        enriched["holdings"],
        txns=all_txns,
        currency=currency,
        rates=rates,
        horizon=clean_horizon,
    )

    # Compute All-Time + YTD realized P&L, dividends, win rate, and complete closed trades log
    current_year = str(datetime.now(UTC).year)
    realized_all_gbp = legacy_realized_gbp
    realized_ytd_gbp = 0.0
    dividends_all_gbp = 0.0
    dividends_ytd_gbp = 0.0
    wins = 0
    losses = 0
    gross_wins_gbp = 0.0
    gross_losses_gbp = 0.0
    closed_trades: list[dict[str, Any]] = []

    for tx in sorted(all_txns, key=lambda x: str(x.get("executed_at", "")), reverse=True):
        act = str(tx.get("action", "")).lower()
        date_str = str(tx.get("executed_at", ""))
        is_ytd = date_str.startswith(current_year)
        if "sell" in act:
            res_gbp = float(tx.get("result") or 0.0)
            realized_all_gbp += res_gbp
            if is_ytd:
                realized_ytd_gbp += res_gbp
            if res_gbp > 0:
                wins += 1
                gross_wins_gbp += res_gbp
            elif res_gbp < 0:
                losses += 1
                gross_losses_gbp += abs(res_gbp)
            pid = str(tx.get("portfolio_id") or "")
            sh = float(tx.get("shares", 0))
            px = float(tx.get("price", 0))
            tx_curr = str(tx.get("currency") or "USD")
            closed_trades.append(
                {
                    "id": str(tx.get("id", "")),
                    "portfolio_id": pid,
                    "portfolio_name": port_name_by_id.get(pid, ""),
                    "date": date_str,
                    "is_ytd": is_ytd,
                    "ticker": str(tx.get("ticker", "")),
                    "shares": sh,
                    "price": px,
                    "currency": tx_curr,
                    "proceeds": round(convert_amount(sh * px, tx_curr, currency, rates), 2),
                    "result": round(convert_amount(res_gbp, "GBP", currency, rates), 2),
                }
            )
        elif "dividend" in act:
            tot = float(tx.get("total") or 0.0)
            div_gbp = (
                tot
                if tot > 0
                else convert_amount(
                    float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0),
                    str(tx.get("currency") or "USD"),
                    "GBP",
                    rates,
                )
            )
            dividends_all_gbp += div_gbp
            if is_ytd:
                dividends_ytd_gbp += div_gbp

    total_closed = len(closed_trades)
    win_rate = round((wins / total_closed) * 100.0, 1) if total_closed > 0 else 0.0
    profit_factor = (
        round(gross_wins_gbp / gross_losses_gbp, 2)
        if gross_losses_gbp > 0
        else (99.0 if gross_wins_gbp > 0 else 0.0)
    )
    avg_win_conv = (
        round(convert_amount(gross_wins_gbp / wins, "GBP", currency, rates), 2) if wins > 0 else 0.0
    )
    avg_loss_conv = (
        round(convert_amount(-gross_losses_gbp / losses, "GBP", currency, rates), 2)
        if losses > 0
        else 0.0
    )

    realized_all_conv = round(convert_amount(realized_all_gbp, "GBP", currency, rates), 2)
    dividends_all_conv = round(convert_amount(dividends_all_gbp, "GBP", currency, rates), 2)
    unrealized_conv = float(enriched["total_pnl"])
    cost_basis_conv = float(enriched["total_cost"])
    net_total_pnl = round(unrealized_conv + realized_all_conv + dividends_all_conv, 2)
    net_total_return_pct = (
        round((net_total_pnl / cost_basis_conv) * 100.0, 2) if cost_basis_conv > 0 else 0.0
    )

    txns_by_port: dict[str, list[dict[str, Any]]] = {}
    for port in portfolios:
        pid = str(port["id"])
        txns_by_port[pid] = [
            t for t in all_txns if t.get("pk") == f"PORT#{pid}" or t.get("portfolio_id") == pid
        ]
    uk_tax = _compute_uk_tax_summary(portfolios, txns_by_port, currency, rates)

    return {
        **analytics,
        "uk_tax": uk_tax,
        "actual_return": {
            "currency": currency,
            "market_value": float(enriched["total_value"]),
            "cost_basis": cost_basis_conv,
            "unrealized_pnl": unrealized_conv,
            "realized_pnl": realized_all_conv,
            "dividends": dividends_all_conv,
            "net_total_pnl": net_total_pnl,
            "net_total_return_pct": net_total_return_pct,
        },
        "realized": {
            "currency": currency,
            "all_time_pnl": realized_all_conv,
            "ytd_pnl": round(convert_amount(realized_ytd_gbp, "GBP", currency, rates), 2),
            "all_time_dividends": dividends_all_conv,
            "ytd_dividends": round(convert_amount(dividends_ytd_gbp, "GBP", currency, rates), 2),
            "closed_trades_count": total_closed,
            "wins_count": wins,
            "losses_count": losses,
            "win_rate_pct": win_rate,
            "profit_factor": profit_factor,
            "avg_win": avg_win_conv,
            "avg_loss": avg_loss_conv,
            "recent_sells": closed_trades,
        },
    }


def _is_isa_portfolio(port: dict[str, Any]) -> bool:
    name = str(port.get("name", "")).lower()
    broker = str(port.get("broker", "")).lower()
    return "isa" in name or "isa" in broker


def _current_uk_tax_year() -> tuple[str, str, str]:
    """Return (label, start_iso, end_iso) for the current UK tax year (6 Apr - 5 Apr)."""
    now = datetime.now(UTC)
    start_year = now.year if (now.month, now.day) >= (4, 6) else now.year - 1
    end_year = start_year + 1
    return (
        f"{start_year}/{str(end_year)[2:]}",
        f"{start_year:04d}-04-06",
        f"{end_year:04d}-04-05",
    )


def _compute_uk_tax_summary(
    portfolios: list[dict[str, Any]],
    txns_by_port: dict[str, list[dict[str, Any]]],
    currency: str,
    rates: dict[str, float],
) -> dict[str, Any]:
    """Compute UK Tax Year (6 Apr - 5 Apr) ISA £20k allowance & £3k CGT allowance summary."""
    ty_label, ty_start, ty_end = _current_uk_tax_year()
    isa_owners: set[str] = set()
    isa_deposits_gbp = 0.0
    isa_net_buys_gbp = 0.0
    isa_has_deposit_rows = False
    isa_realized_gbp = 0.0
    taxable_realized_gbp = 0.0
    isa_dividends_gbp = 0.0
    taxable_dividends_gbp = 0.0

    for port in portfolios:
        pid = str(port["id"])
        is_isa = _is_isa_portfolio(port)
        if is_isa:
            isa_owners.add(str(port.get("owner_id") or "default"))
        for tx in txns_by_port.get(pid, []):
            dt = str(tx.get("executed_at", ""))[:10]
            if not (ty_start <= dt <= ty_end):
                continue
            act = str(tx.get("action", "")).lower()
            if "deposit" in act and "withdraw" not in act:
                amt = convert_amount(
                    abs(float(tx.get("total") or 0.0)),
                    str(tx.get("currency") or "GBP"),
                    "GBP",
                    rates,
                )
                if is_isa and amt > 0:
                    isa_has_deposit_rows = True
                    isa_deposits_gbp += amt
            elif "sell" in act:
                res = float(tx.get("result") or 0.0)
                if is_isa:
                    isa_realized_gbp += res
                else:
                    taxable_realized_gbp += res
            elif "dividend" in act:
                tot = float(tx.get("total") or 0.0)
                if tot <= 0:
                    gross = float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0)
                    tot = convert_amount(gross, str(tx.get("currency") or "USD"), "GBP", rates)
                if is_isa:
                    isa_dividends_gbp += tot
                else:
                    taxable_dividends_gbp += tot
            elif "buy" in act and is_isa:
                tot = float(tx.get("total") or 0.0)
                if tot <= 0:
                    gross = float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0)
                    tot = convert_amount(gross, str(tx.get("currency") or "USD"), "GBP", rates)
                isa_net_buys_gbp += tot

    isa_allowance_gbp = 20000.0 * max(1, len(isa_owners))
    isa_used_gbp = isa_deposits_gbp if isa_has_deposit_rows else isa_net_buys_gbp
    cgt_allowance_gbp = 3000.0
    div_allowance_gbp = 500.0

    def c(gbp: float) -> float:
        return round(convert_amount(gbp, "GBP", currency, rates), 2)

    return {
        "tax_year": ty_label,
        "start_date": ty_start,
        "end_date": ty_end,
        "currency": currency,
        "isa_allowance": c(isa_allowance_gbp),
        "isa_used": c(isa_used_gbp),
        "isa_remaining": c(max(0.0, isa_allowance_gbp - isa_used_gbp)),
        "isa_used_source": "deposits" if isa_has_deposit_rows else "buys_estimate",
        "isa_realized_tax_free": c(isa_realized_gbp),
        "isa_dividends_tax_free": c(isa_dividends_gbp),
        "cgt_allowance": c(cgt_allowance_gbp),
        "taxable_realized_gains": c(taxable_realized_gbp),
        "cgt_remaining": c(max(0.0, cgt_allowance_gbp - max(0.0, taxable_realized_gbp))),
        "cgt_over_allowance": c(max(0.0, taxable_realized_gbp - cgt_allowance_gbp)),
        "dividend_allowance": c(div_allowance_gbp),
        "taxable_dividends": c(taxable_dividends_gbp),
    }


@router.get("/tax/uk-summary")
def uk_tax_summary(
    currency: str = "GBP",
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    portfolios = list_portfolios(scope=scope, ctx=ctx)
    rates = get_fx_rates()
    txns_by_port = {str(p["id"]): query_prefix(f"PORT#{p['id']}", "TX#") for p in portfolios}
    return _compute_uk_tax_summary(portfolios, txns_by_port, currency, rates)


@router.get("/portfolios/unified")
def unified_portfolio(
    currency: str = "GBP",
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    portfolios = list_portfolios(scope=scope, ctx=ctx)
    all_holdings: list[dict[str, Any]] = []
    realized_gbp = 0.0
    for port in portfolios:
        realized_gbp += float(port.get("realized_pnl_gbp", 0.0))
        all_holdings.extend(query_prefix(f"PORT#{port['id']}", "HOLDING#"))

    summary = _enrich_holdings(all_holdings, currency)
    summary["realized_pnl"] = round(convert_amount(realized_gbp, "GBP", currency), 2)
    summary["portfolios"] = portfolios
    return summary


@router.get("/portfolios/{portfolio_id}")
def get_portfolio_detail(
    portfolio_id: str,
    currency: str = "GBP",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    holdings = query_prefix(f"PORT#{portfolio_id}", "HOLDING#")
    summary = _enrich_holdings(holdings, currency)
    summary["id"] = portfolio_id
    summary["name"] = port["name"]
    summary["broker"] = port.get("broker", "Manual")
    summary["realized_pnl"] = round(
        convert_amount(float(port.get("realized_pnl_gbp", 0.0)), "GBP", currency), 2
    )
    return summary


@router.post("/portfolios/{portfolio_id}/holdings")
def upsert_holding(
    portfolio_id: str,
    payload: HoldingUpsert,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")

    ticker = payload.ticker.strip().upper()
    return put_item(
        {
            "pk": f"PORT#{portfolio_id}",
            "sk": f"HOLDING#{ticker}",
            "id": f"{portfolio_id}_{ticker}",
            "portfolio_id": portfolio_id,
            "ticker": ticker,
            "name": payload.name.strip() or ticker,
            "shares": payload.shares,
            "avg_cost": payload.avg_cost,
            "currency": payload.currency,
            "market": payload.market,
            "sector": payload.sector,
            "updated_at": utc_now_iso(),
        }
    )


@router.delete("/portfolios/{portfolio_id}/holdings/{ticker}")
def delete_holding(
    portfolio_id: str,
    ticker: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    delete_item(f"PORT#{portfolio_id}", f"HOLDING#{ticker.upper()}")
    return {"status": "deleted", "ticker": ticker.upper()}


DUST_SHARES_THRESHOLD = 1e-4


def _tx_sort_key(tx: dict[str, Any]) -> tuple[str, int, str]:
    """Chronological ordering: buys/vests before sells before dividends on same day."""
    act = str(tx.get("action") or "").lower()
    if "sell" in act:
        rank = 1
    elif "dividend" in act:
        rank = 2
    else:
        rank = 0
    return (str(tx.get("executed_at") or "")[:10], rank, str(tx.get("id") or ""))


def _is_position_affecting_action(action: str) -> bool:
    low = action.lower()
    return not any(k in low for k in ("deposit", "withdraw", "dividend", "split"))


def _dividend_amount_gbp(tx: dict[str, Any], rates: dict[str, float]) -> float:
    tot = float(tx.get("total") or 0.0)
    if tot > 0:
        tot_curr = str(
            tx.get("total_currency")
            or (
                "GBP"
                if str(tx.get("id") or "").startswith("manual_")
                else tx.get("currency") or "USD"
            )
        )
        return convert_amount(tot, tot_curr, "GBP", rates)
    gross = float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0)
    return convert_amount(gross, str(tx.get("currency") or "USD"), "GBP", rates)


def recompute_portfolio(
    portfolio_id: str,
    tickers: set[str] | list[str] | None = None,
    *,
    household_id: str | None = None,
    port: dict[str, Any] | None = None,
    rates: dict[str, float] | None = None,
    remove_untracked_holdings: bool = False,
) -> dict[str, Any]:
    """Deterministically replay the chronological TX# ledger to recompute holdings, P&L & dividends.

    Shared by record_trade, delete_trade, move_trade, and import_broker_csv so average cost,
    realized P&L (GBP), dividends (GBP), and holding cleanup can never drift.
    """
    fx = rates or get_fx_rates()
    all_txns = query_prefix(f"PORT#{portfolio_id}", "TX#")
    ordered_txns = sorted(all_txns, key=_tx_sort_key)

    positions: dict[str, dict[str, Any]] = {}
    total_realized_gbp = 0.0
    total_dividends_gbp = 0.0
    tx_results_by_id: dict[str, float] = {}

    for tx in ordered_txns:
        act = str(tx.get("action") or "").lower()
        tx_id = str(tx.get("id") or "")

        if "deposit" in act or "withdraw" in act or "split" in act:
            continue

        if "dividend" in act:
            total_dividends_gbp += _dividend_amount_gbp(tx, fx)
            continue

        ticker = str(tx.get("ticker") or "").strip().upper()
        if not ticker or ticker == "CASH":
            continue

        shares = float(tx.get("shares") or 0.0)
        price = float(tx.get("price") or 0.0)
        tx_curr = str(tx.get("currency") or "USD")
        tx_name = str(tx.get("name") or "").strip()

        if "sell" in act:
            pos = positions.get(ticker)
            if pos and pos["shares"] > 0:
                avg_cost = pos["total_cost"] / pos["shares"]
                sold = min(shares, pos["shares"])
                pnl_gbp = round(convert_amount((price - avg_cost) * sold, tx_curr, "GBP", fx), 2)
                pos["shares"] -= sold
                pos["total_cost"] = max(0.0, pos["shares"] * avg_cost)
                if abs(float(tx.get("result") or 0.0) - pnl_gbp) > 1e-6:
                    tx["result"] = pnl_gbp
                    put_item(tx)
                tx_results_by_id[tx_id] = pnl_gbp
                total_realized_gbp += pnl_gbp
            else:
                pnl_gbp = round(float(tx.get("result") or 0.0), 2)
                tx_results_by_id[tx_id] = pnl_gbp
                total_realized_gbp += pnl_gbp
            continue

        if shares <= 0:
            continue

        pos = positions.setdefault(
            ticker,
            {
                "ticker": ticker,
                "name": tx_name or ticker,
                "shares": 0.0,
                "total_cost": 0.0,
                "currency": tx_curr,
            },
        )
        pos["shares"] += shares
        pos["total_cost"] += shares * price
        if tx_name and (tx_name.upper() != ticker or pos["name"] == ticker):
            pos["name"] = tx_name
        pos["currency"] = tx_curr

    existing_holdings: dict[str, dict[str, Any]] = {
        str(h.get("ticker") or "").upper(): h
        for h in query_prefix(f"PORT#{portfolio_id}", "HOLDING#")
    }

    if tickers is not None:
        target_tickers = {
            str(t).strip().upper()
            for t in tickers
            if str(t).strip() and str(t).strip().upper() != "CASH"
        }
    else:
        target_tickers = set(positions.keys())
        if remove_untracked_holdings:
            target_tickers |= set(existing_holdings.keys())

    now = utc_now_iso()
    holding_snapshots: list[dict[str, Any]] = []
    active_target_count = 0

    for tk in sorted(target_tickers):
        pos = positions.get(tk)
        if pos and pos["shares"] > DUST_SHARES_THRESHOLD:
            clean_shares = round(pos["shares"], 6)
            avg_cost = round(pos["total_cost"] / pos["shares"], 4)
            cost_basis = round(clean_shares * avg_cost, 2)
            prev = existing_holdings.get(tk) or {}
            inferred_market = (
                "UK"
                if tk.endswith(".L")
                else "IN"
                if (tk.endswith((".NS", ".BO")) or pos["currency"] == "INR")
                else "US"
            )
            saved = put_item(
                {
                    "pk": f"PORT#{portfolio_id}",
                    "sk": f"HOLDING#{tk}",
                    "id": f"{portfolio_id}_{tk}",
                    "portfolio_id": portfolio_id,
                    "ticker": tk,
                    "name": pos["name"] or str(prev.get("name") or tk),
                    "shares": clean_shares,
                    "avg_cost": avg_cost,
                    "cost_basis": cost_basis,
                    "currency": pos["currency"],
                    "market": str(prev.get("market") or inferred_market),
                    "sector": str(prev.get("sector") or "Equity"),
                    "updated_at": now,
                }
            )
            active_target_count += 1
            holding_snapshots.append(
                {
                    "ticker": tk,
                    "name": saved["name"],
                    "shares": saved["shares"],
                    "avg_cost": saved["avg_cost"],
                    "cost_basis": saved["cost_basis"],
                    "currency": saved["currency"],
                    "market": saved["market"],
                    "status": "active",
                }
            )
        else:
            if tk in existing_holdings:
                delete_item(f"PORT#{portfolio_id}", f"HOLDING#{tk}")
            holding_snapshots.append(
                {
                    "ticker": tk,
                    "shares": 0.0,
                    "avg_cost": 0.0,
                    "cost_basis": 0.0,
                    "status": "deleted",
                }
            )

    untouched_count = sum(1 for tk in existing_holdings if tk not in target_tickers)
    realized_pnl_gbp = round(total_realized_gbp, 2)
    dividends_ytd_gbp = round(total_dividends_gbp, 2)

    port_item = port
    if port_item is None and household_id:
        port_item = get_item(f"HH#{household_id}", f"PORT#{portfolio_id}")
    if port_item is not None:
        port_item["realized_pnl_gbp"] = realized_pnl_gbp
        port_item["dividends_ytd_gbp"] = dividends_ytd_gbp
        port_item["updated_at"] = now
        put_item(port_item)

    return {
        "portfolio_id": portfolio_id,
        "realized_pnl_gbp": realized_pnl_gbp,
        "dividends_ytd_gbp": dividends_ytd_gbp,
        "updated_at": now,
        "holdings": holding_snapshots,
        "total_holdings_count": active_target_count + untouched_count,
        "tx_results_by_id": tx_results_by_id,
    }


def _build_manual_trade_item(
    portfolio_id: str,
    payload: ManualTradeCreate,
    rates: dict[str, float],
) -> tuple[dict[str, Any], str | None, str | None]:
    """Validate a ManualTradeCreate and build its DynamoDB TX# item.

    Returns (tx_item, affected_holding_ticker_or_none, explicit_external_id_or_none).
    """
    action = payload.action.lower()
    exec_date = (payload.executed_at or datetime.now(UTC).strftime("%Y-%m-%d"))[:10]
    explicit_ext_id = (payload.external_id or "").strip() or None
    tx_id = explicit_ext_id or f"manual_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()

    if action in ("deposit", "withdraw"):
        amount = payload.total or payload.price
        if amount <= 0:
            raise HTTPException(status_code=400, detail="Amount must be greater than zero")
        action_label = "Deposit" if action == "deposit" else "Withdrawal"
        return (
            {
                "pk": f"PORT#{portfolio_id}",
                "sk": f"TX#{exec_date}#{tx_id}",
                "id": tx_id,
                "external_id": tx_id,
                "action": action_label,
                "ticker": "CASH",
                "name": payload.name.strip() or action_label,
                "shares": 0.0,
                "price": 0.0,
                "currency": payload.currency,
                "result": 0.0,
                "total": round(amount, 2),
                "executed_at": exec_date,
                "imported_at": now,
            },
            None,
            explicit_ext_id,
        )

    ticker = payload.ticker.strip().upper()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker is required for stock trades")

    if action == "dividend":
        raw_div = payload.total or (payload.shares * payload.price)
        amount_gbp = round(convert_amount(raw_div, payload.currency, "GBP", rates), 2)
        return (
            {
                "pk": f"PORT#{portfolio_id}",
                "sk": f"TX#{exec_date}#{tx_id}",
                "id": tx_id,
                "external_id": tx_id,
                "action": "Dividend",
                "ticker": ticker,
                "name": payload.name.strip() or ticker,
                "shares": payload.shares,
                "price": payload.price,
                "currency": payload.currency,
                "result": 0.0,
                "total": amount_gbp,
                "total_currency": "GBP",
                "executed_at": exec_date,
                "imported_at": now,
            },
            None,
            explicit_ext_id,
        )

    if payload.shares <= 0 or payload.price < 0:
        raise HTTPException(status_code=400, detail="Shares must be > 0 and price >= 0")

    total_gbp = round(
        convert_amount(payload.shares * payload.price, payload.currency, "GBP", rates), 2
    )
    return (
        {
            "pk": f"PORT#{portfolio_id}",
            "sk": f"TX#{exec_date}#{tx_id}",
            "id": tx_id,
            "external_id": tx_id,
            "action": "Market sell" if action == "sell" else "Market buy",
            "ticker": ticker,
            "name": payload.name.strip() or ticker,
            "shares": round(payload.shares, 6),
            "price": round(payload.price, 4),
            "currency": payload.currency,
            "result": 0.0,
            "total": total_gbp,
            "total_currency": "GBP",
            "executed_at": exec_date,
            "imported_at": now,
        },
        ticker,
        explicit_ext_id,
    )


@router.post("/portfolios/{portfolio_id}/trades")
def record_manual_trade(
    portfolio_id: str,
    payload: ManualTradeCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Record a manual BUY / SELL / DEPOSIT / WITHDRAW / DIVIDEND and recompute holdings."""
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")

    rates = get_fx_rates()
    tx_data, affected_ticker, explicit_ext_id = _build_manual_trade_item(
        portfolio_id=portfolio_id,
        payload=payload,
        rates=rates,
    )

    if explicit_ext_id:
        existing_txns = query_prefix(f"PORT#{portfolio_id}", "TX#")
        existing_match = next(
            (
                t
                for t in existing_txns
                if str(t.get("external_id") or "") == explicit_ext_id
                or str(t.get("id") or "") == explicit_ext_id
            ),
            None,
        )
        if existing_match is not None:
            return {
                "portfolio_id": portfolio_id,
                "duplicate": True,
                "skipped_duplicates": [explicit_ext_id],
                "transaction": existing_match,
                "realized_pnl_gbp": 0.0,
            }

    tx_item = put_item(tx_data)
    affected = {affected_ticker} if affected_ticker else set()
    recomp = recompute_portfolio(portfolio_id, tickers=affected, port=port, rates=rates)
    tx_realized = round(float(recomp["tx_results_by_id"].get(str(tx_item["id"]), 0.0)), 2)
    if tx_realized != 0.0:
        tx_item["result"] = tx_realized

    return {
        "transaction": tx_item,
        "portfolio_id": portfolio_id,
        "realized_pnl_gbp": tx_realized,
        "skipped_duplicates": [],
    }


@router.post("/portfolios/{portfolio_id}/trades/bulk")
def record_manual_trades_bulk(
    portfolio_id: str,
    payload: ManualTradeBulkRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Record 1-100 manual trades in chronological order with optional external_id dedup."""
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")

    rates = get_fx_rates()
    existing_txns = query_prefix(f"PORT#{portfolio_id}", "TX#")
    seen_ext_ids: set[str] = {
        str(t.get("external_id")) for t in existing_txns if t.get("external_id")
    } | {str(t.get("id")) for t in existing_txns if t.get("id")}

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    ordered = sorted(
        payload.trades,
        key=lambda t: (
            (t.executed_at or today)[:10],
            0 if t.action in ("buy", "deposit") else 1,
        ),
    )

    recorded: list[dict[str, Any]] = []
    skipped_duplicates: list[str] = []
    affected_tickers: set[str] = set()

    for item in ordered:
        tx_data, affected_ticker, explicit_ext_id = _build_manual_trade_item(
            portfolio_id=portfolio_id,
            payload=item,
            rates=rates,
        )
        if explicit_ext_id and explicit_ext_id in seen_ext_ids:
            skipped_duplicates.append(explicit_ext_id)
            continue
        seen_ext_ids.add(str(tx_data["id"]))
        saved = put_item(tx_data)
        recorded.append(saved)
        if affected_ticker:
            affected_tickers.add(affected_ticker)

    if recorded:
        recomp = recompute_portfolio(portfolio_id, tickers=affected_tickers, port=port, rates=rates)
        tx_results = recomp["tx_results_by_id"]
        total_realized = 0.0
        for tx in recorded:
            res_gbp = round(float(tx_results.get(str(tx["id"]), 0.0)), 2)
            tx["result"] = res_gbp
            total_realized += res_gbp
        port_realized = recomp["realized_pnl_gbp"]
        port_dividends = recomp["dividends_ytd_gbp"]
    else:
        total_realized = 0.0
        port_realized = round(float(port.get("realized_pnl_gbp") or 0.0), 2)
        port_dividends = round(float(port.get("dividends_ytd_gbp") or 0.0), 2)

    return {
        "portfolio_id": portfolio_id,
        "count": len(recorded),
        "skipped_duplicates": skipped_duplicates,
        "realized_pnl_gbp": round(total_realized, 2),
        "portfolio_realized_pnl_gbp": port_realized,
        "dividends_ytd_gbp": port_dividends,
        "transactions": recorded,
    }


def _normalize_trade_ids(
    trade_id: str | None = None,
    trade_ids: list[str] | None = None,
    *,
    max_items: int = 50,
) -> list[str]:
    raw: list[str] = []
    if trade_id is not None and str(trade_id).strip():
        raw.append(str(trade_id).strip())
    if trade_ids is not None:
        for tid in trade_ids:
            cleaned = str(tid).strip()
            if cleaned:
                raw.append(cleaned)
    deduped = list(dict.fromkeys(raw))
    if not deduped:
        raise HTTPException(
            status_code=400,
            detail="Provide trade_id or a non-empty trade_ids array (1-50 IDs)",
        )
    if len(deduped) > max_items:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {max_items} trade IDs per request",
        )
    return deduped


@router.post("/portfolios/{portfolio_id}/trades/delete")
def delete_trades(
    portfolio_id: str,
    payload: TradeDeleteRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Delete one or more trades from a portfolio and deterministically recompute its ledger."""
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")

    target_ids = _normalize_trade_ids(payload.trade_id, payload.trade_ids, max_items=50)
    existing_txns = query_prefix(f"PORT#{portfolio_id}", "TX#")
    by_id = {str(t.get("id")): t for t in existing_txns if t.get("id")}
    by_ext = {str(t.get("external_id")): t for t in existing_txns if t.get("external_id")}

    deleted_ids: list[str] = []
    not_found_ids: list[str] = []
    deleted_sks: set[str] = set()
    affected_tickers: set[str] = set()

    for req_id in target_ids:
        tx = by_id.get(req_id) or by_ext.get(req_id)
        if not tx or str(tx["sk"]) in deleted_sks:
            not_found_ids.append(req_id)
            continue
        delete_item(str(tx["pk"]), str(tx["sk"]))
        deleted_sks.add(str(tx["sk"]))
        deleted_ids.append(req_id)
        ticker = str(tx.get("ticker") or "").strip().upper()
        if (
            ticker
            and ticker != "CASH"
            and _is_position_affecting_action(str(tx.get("action") or ""))
        ):
            affected_tickers.add(ticker)

    if deleted_ids:
        recomp = recompute_portfolio(portfolio_id, tickers=affected_tickers, port=port)
        return {
            "portfolio_id": portfolio_id,
            "deleted_ids": deleted_ids,
            "not_found_ids": not_found_ids,
            "realized_pnl_gbp": recomp["realized_pnl_gbp"],
            "dividends_ytd_gbp": recomp["dividends_ytd_gbp"],
            "updated_at": recomp["updated_at"],
            "holdings": recomp["holdings"],
        }

    return {
        "portfolio_id": portfolio_id,
        "deleted_ids": [],
        "not_found_ids": not_found_ids,
        "realized_pnl_gbp": round(float(port.get("realized_pnl_gbp") or 0.0), 2),
        "dividends_ytd_gbp": round(float(port.get("dividends_ytd_gbp") or 0.0), 2),
        "updated_at": port.get("updated_at"),
        "holdings": [],
    }


@router.delete("/portfolios/{portfolio_id}/trades/{trade_id}")
def delete_single_trade(
    portfolio_id: str,
    trade_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Delete a single trade by ID and deterministically recompute its portfolio ledger."""
    return delete_trades(
        portfolio_id=portfolio_id,
        payload=TradeDeleteRequest(trade_id=trade_id),
        ctx=ctx,
    )


@router.post("/portfolios/trades/move")
def move_trades(
    payload: TradeMoveRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Move 1-50 trades from source portfolio to target portfolio and recompute both ledgers."""
    source_id = payload.source_portfolio_id.strip()
    target_id = payload.target_portfolio_id.strip()
    if source_id == target_id:
        raise HTTPException(
            status_code=400,
            detail="source_portfolio_id and target_portfolio_id must be different",
        )

    src_port = get_item(f"HH#{ctx.household_id}", f"PORT#{source_id}")
    if not src_port:
        raise HTTPException(status_code=404, detail="Source portfolio not found")
    tgt_port = get_item(f"HH#{ctx.household_id}", f"PORT#{target_id}")
    if not tgt_port:
        raise HTTPException(status_code=404, detail="Target portfolio not found")

    target_ids = _normalize_trade_ids(trade_ids=payload.trade_ids, max_items=50)
    source_txns = query_prefix(f"PORT#{source_id}", "TX#")
    by_id = {str(t.get("id")): t for t in source_txns if t.get("id")}
    by_ext = {str(t.get("external_id")): t for t in source_txns if t.get("external_id")}

    moved_ids: list[str] = []
    not_found_ids: list[str] = []
    moved_sks: set[str] = set()
    affected_tickers: set[str] = set()

    for req_id in target_ids:
        tx = by_id.get(req_id) or by_ext.get(req_id)
        if not tx or str(tx["sk"]) in moved_sks:
            not_found_ids.append(req_id)
            continue

        new_tx = {
            **tx,
            "pk": f"PORT#{target_id}",
            "sk": str(tx["sk"]),
        }
        put_item(new_tx)
        delete_item(str(tx["pk"]), str(tx["sk"]))

        moved_sks.add(str(tx["sk"]))
        moved_ids.append(req_id)
        ticker = str(tx.get("ticker") or "").strip().upper()
        if (
            ticker
            and ticker != "CASH"
            and _is_position_affecting_action(str(tx.get("action") or ""))
        ):
            affected_tickers.add(ticker)

    if moved_ids:
        rates = get_fx_rates()
        src_recomp = recompute_portfolio(
            source_id, tickers=affected_tickers, port=src_port, rates=rates
        )
        tgt_recomp = recompute_portfolio(
            target_id, tickers=affected_tickers, port=tgt_port, rates=rates
        )
        src_summary = {
            "portfolio_id": source_id,
            "name": src_port.get("name", ""),
            "realized_pnl_gbp": src_recomp["realized_pnl_gbp"],
            "dividends_ytd_gbp": src_recomp["dividends_ytd_gbp"],
            "updated_at": src_recomp["updated_at"],
            "holdings": src_recomp["holdings"],
        }
        tgt_summary = {
            "portfolio_id": target_id,
            "name": tgt_port.get("name", ""),
            "realized_pnl_gbp": tgt_recomp["realized_pnl_gbp"],
            "dividends_ytd_gbp": tgt_recomp["dividends_ytd_gbp"],
            "updated_at": tgt_recomp["updated_at"],
            "holdings": tgt_recomp["holdings"],
        }
    else:
        src_summary = {
            "portfolio_id": source_id,
            "name": src_port.get("name", ""),
            "realized_pnl_gbp": round(float(src_port.get("realized_pnl_gbp") or 0.0), 2),
            "dividends_ytd_gbp": round(float(src_port.get("dividends_ytd_gbp") or 0.0), 2),
            "updated_at": src_port.get("updated_at"),
            "holdings": [],
        }
        tgt_summary = {
            "portfolio_id": target_id,
            "name": tgt_port.get("name", ""),
            "realized_pnl_gbp": round(float(tgt_port.get("realized_pnl_gbp") or 0.0), 2),
            "dividends_ytd_gbp": round(float(tgt_port.get("dividends_ytd_gbp") or 0.0), 2),
            "updated_at": tgt_port.get("updated_at"),
            "holdings": [],
        }

    return {
        "moved_ids": moved_ids,
        "not_found_ids": not_found_ids,
        "source_portfolio": src_summary,
        "target_portfolio": tgt_summary,
    }


@router.post("/portfolios/{portfolio_id}/import/csv")
async def import_broker_csv(
    portfolio_id: str,
    file: UploadFile = File(...),
    mode: str = "merge",
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    port = get_item(f"HH#{ctx.household_id}", f"PORT#{portfolio_id}")
    if not port:
        raise HTTPException(status_code=404, detail="Portfolio not found")

    raw_bytes = await file.read()
    parsed = parse_broker_csv(raw_bytes.decode("utf-8", errors="ignore"))

    existing_txns = query_prefix(f"PORT#{portfolio_id}", "TX#")
    seen_ext_ids = {t.get("external_id") for t in existing_txns if t.get("external_id")}

    new_txns: list[dict[str, Any]] = []
    for tx in parsed:
        ext_id = tx.get("external_id")
        if ext_id and ext_id in seen_ext_ids:
            continue
        tx_id = ext_id or f"tx_{uuid.uuid4().hex[:10]}"
        item = {
            "pk": f"PORT#{portfolio_id}",
            "sk": f"TX#{tx['executed_at']}#{tx_id}",
            "id": tx_id,
            **tx,
            "imported_at": utc_now_iso(),
        }
        put_item(item)
        existing_txns.append(item)
        new_txns.append(item)
        if ext_id:
            seen_ext_ids.add(ext_id)

    rates = get_fx_rates()
    cutoff = str(port.get("holdings_as_of") or "")
    if mode == "replace" or not cutoff:
        # Order-independent recompute from full TX# ledger (handles out-of-order CSV chunks
        # like 2026 uploaded before 2025, including sells, without dropping older vests/buys).
        # In merge mode, preserve any manually added holdings whose ticker has no TX# history.
        recomp = recompute_portfolio(
            portfolio_id,
            tickers=None,
            port=port,
            rates=rates,
            remove_untracked_holdings=(mode == "replace"),
        )
        return {
            "imported_transactions": len(new_txns),
            "holdings_count": recomp["total_holdings_count"],
            "realized_pnl_gbp": recomp["realized_pnl_gbp"],
            "dividends_ytd_gbp": recomp["dividends_ytd_gbp"],
        }

    # Legacy migrated baseline portfolio: preserve pre-migration holdings snapshot and
    # only apply newly imported trades strictly after the frozen baseline cutoff
    current_map: dict[str, dict[str, Any]] = {
        str(h["ticker"]).upper(): h for h in query_prefix(f"PORT#{portfolio_id}", "HOLDING#")
    }
    realized_pnl = float(port.get("realized_pnl_gbp", 0.0))

    for tx in sorted(new_txns, key=lambda x: str(x.get("executed_at", ""))):
        if cutoff and str(tx.get("executed_at", "")) <= cutoff:
            continue
        ticker = str(tx["ticker"]).upper()
        action = str(tx.get("action", "")).lower()
        shares = float(tx["shares"])
        price = float(tx["price"])

        if "deposit" in action or "withdraw" in action or "split" in action:
            continue

        if "dividend" in action:
            realized_pnl += float(tx.get("result") or 0.0)
            continue

        if "sell" in action:
            existing = current_map.get(ticker)
            if existing:
                old_shares = float(existing["shares"])
                old_avg = float(existing["avg_cost"])
                sold = min(shares, old_shares)
                raw_res = float(tx.get("result") or 0.0)
                if raw_res == 0.0 and sold > 0:
                    tx_curr = str(tx.get("currency") or existing.get("currency") or "USD")
                    pnl_gbp = round(
                        convert_amount((price - old_avg) * sold, tx_curr, "GBP", rates), 2
                    )
                    tx["result"] = pnl_gbp
                    put_item(tx)
                    realized_pnl += pnl_gbp
                else:
                    realized_pnl += raw_res
                remaining = round(old_shares - sold, 6)
                if remaining <= DUST_SHARES_THRESHOLD:
                    delete_item(f"PORT#{portfolio_id}", f"HOLDING#{ticker}")
                    current_map.pop(ticker, None)
                else:
                    existing["shares"] = remaining
                    existing["cost_basis"] = round(remaining * old_avg, 2)
                    existing["updated_at"] = utc_now_iso()
                    put_item(existing)
            continue

        # Buy / Vest / Deposit
        existing = current_map.get(ticker)
        if existing:
            old_shares = float(existing["shares"])
            old_avg = float(existing["avg_cost"])
            total_shares = round(old_shares + shares, 6)
            new_avg = round((old_shares * old_avg + shares * price) / total_shares, 4)
            existing["shares"] = total_shares
            existing["avg_cost"] = new_avg
            existing["cost_basis"] = round(total_shares * new_avg, 2)
            existing["updated_at"] = utc_now_iso()
            put_item(existing)
        else:
            market = "UK" if ticker.endswith(".L") else "IN" if ticker.endswith(".NS") else "US"
            created = put_item(
                {
                    "pk": f"PORT#{portfolio_id}",
                    "sk": f"HOLDING#{ticker}",
                    "id": f"{portfolio_id}_{ticker}",
                    "portfolio_id": portfolio_id,
                    "ticker": ticker,
                    "name": str(tx.get("name") or ticker),
                    "shares": round(shares, 6),
                    "avg_cost": round(price, 4),
                    "cost_basis": round(shares * price, 2),
                    "currency": str(tx.get("currency") or "USD"),
                    "market": market,
                    "sector": "Equity",
                    "updated_at": utc_now_iso(),
                }
            )
            current_map[ticker] = created

    holdings = list(current_map.values())

    # Always derive realized P&L and dividends cleanly from all stored TX# history (GBP)
    total_realized_gbp = 0.0
    total_dividends_gbp = 0.0
    for tx in existing_txns:
        act = str(tx.get("action", "")).lower()
        if "dividend" in act:
            total_dividends_gbp += _dividend_amount_gbp(tx, rates)
        elif "sell" in act:
            res = float(tx.get("result") or 0.0)
            if res != 0.0:
                total_realized_gbp += res

    if total_realized_gbp != 0.0:
        port["realized_pnl_gbp"] = round(total_realized_gbp, 2)
    port["dividends_ytd_gbp"] = round(total_dividends_gbp, 2)

    port["updated_at"] = utc_now_iso()
    put_item(port)

    return {
        "imported_transactions": len(new_txns),
        "holdings_count": len(holdings),
        "realized_pnl_gbp": port["realized_pnl_gbp"],
        "dividends_ytd_gbp": port["dividends_ytd_gbp"],
    }
