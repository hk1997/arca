"""Local stdio MCP server for Arca Personal Finance & Wealth OS.

Connects Gemini CLI (or any MCP client) to your live Arca API using a revocable Personal API Key
(`ARCA_API_KEY`) against `/api/key/v1/*`.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

DEFAULT_API_URL = "https://arca.hardikkhandelwal.com/api/key/v1"

RO_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)
WRITE_IDEMPOTENT_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
DESTRUCTIVE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
)

mcp = FastMCP(
    "arca",
    instructions=(
        "Arca is the user's household personal finance, wealth, and Second Brain OS (UK/India/US/EU "
        "multi-currency: GBP, USD, INR, EUR). Prefer `get_daily_snapshot` for a 1-call overview of "
        "net worth, spend, pinned memories, open todos, and workout streaks. Prefer batch writes: "
        "`log_expenses_bulk` (supports negative amounts or `is_refund=true` / `entry_type='credit'` "
        "for refunds), `update_expense(items=[...])`, `delete_expense(expense_ids=[...])`, "
        "`brain_upsert(items=[...])`, and `vault_upsert(items=[...])`. "
        "Vault tools are strictly write-only sealed boxes and can never read back passwords. "
        "Use `get_goal_map`, `upsert_goal_node`, and `delete_goal_node` to inspect and update "
        "the living Goal Mind Map wired to live Arca telemetry. "
        "Use `log_focus_sprint`, `get_focus_telemetry`, and `update_milestone_premortem` for "
        "Huberman ultradian focus sprints, daily load guardrails, and milestone pre-mortems. "
        "Use `get_goal_alignment_audit`, `resolve_orphan_todo`, and `generate_executive_review` "
        "for HBR strategic audits (Porter 3-pillar cap, unwired lagging milestones, orphan "
        "Second Brain todos) and quarterly double-loop executive reviews. "
        "Use `request_arca_feature`, `list_feature_requests`, and `manage_feature_request` to "
        "queue, inspect, approve, or iterate on autonomous Arca code changes. "
        "For the S3-backed, facts-first Document Hub across Hardik, Saumya, Household, and Parents, "
        "use `docs_search`, `docs_get_brief`, `docs_expiring`, and `docs_upsert_metadata`."
    ),
)


def _api_base() -> str:
    return os.environ.get("ARCA_API_URL", DEFAULT_API_URL).rstrip("/")


def _headers() -> dict[str, str]:
    api_key = os.environ.get("ARCA_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "ARCA_API_KEY is not set. Generate one in Arca → Hub → MCP & API Keys and configure "
            "it in ~/.gemini/settings.json."
        )
    return {"X-API-Key": api_key, "User-Agent": "ArcaMCP/0.1"}


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 25.0,
) -> Any:
    url = f"{_api_base()}/{path.lstrip('/')}"
    with httpx.Client(timeout=timeout) as client:
        resp = client.request(method, url, headers=_headers(), params=params, json=json_body)
    if resp.status_code >= 400:
        raise RuntimeError(f"Arca API error ({resp.status_code}): {resp.text}")
    return resp.json()


def _upload_file(
    path: str,
    file_path: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    p = Path(file_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"CSV file not found: {p}")
    url = f"{_api_base()}/{path.lstrip('/')}"
    with p.open("rb") as fh, httpx.Client(timeout=timeout) as client:
        resp = client.post(
            url,
            headers=_headers(),
            params=params,
            files={"file": (p.name, fh, "text/csv")},
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Arca upload error ({resp.status_code}): {resp.text}")
    return resp.json()


# ── Wealth, Net Worth & Commodities ───────────────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_daily_snapshot(
    scope: Literal["household", "solo"] = "household",
    currency: Literal["GBP", "USD", "INR"] = "GBP",
    month: str | None = None,
) -> dict[str, Any]:
    """1-call overview: net worth, current-month spend by category, pinned memories, open todos & workout streaks."""
    target_month = month or datetime.now(UTC).strftime("%Y-%m")
    nw = get_net_worth(scope=scope, currency=currency)
    exp = list_expenses(month=target_month, scope=scope, limit=100)
    brief = brain_briefing(scope=scope)
    indiv_gbp = round(exp["total_gbp"] - exp["joint_gbp"], 2)
    return {
        "scope": scope,
        "currency": currency,
        "month": target_month,
        "net_worth": nw,
        "month_spend": {
            "month": target_month,
            "count": exp["count"],
            "total_gbp": exp["total_gbp"],
            "gross_spend_gbp": exp["gross_spend_gbp"],
            "refunds_gbp": exp["refunds_gbp"],
            "joint_gbp": exp["joint_gbp"],
            "individual_gbp": 0.0 if indiv_gbp == 0.0 else indiv_gbp,
            "by_category_gbp": exp["by_category_gbp"],
        },
        "brain": brief,
        "documents_expiring": brief.get("documents_expiring")
        or {"days": 90, "count": 0, "expired_count": 0, "within_30d_count": 0, "within_90d_count": 0, "highlights": []},
    }


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_net_worth(
    scope: Literal["household", "solo"] = "household",
    currency: Literal["GBP", "USD", "INR"] = "GBP",
) -> dict[str, Any]:
    """Get live household or personal net worth, assets, liabilities, equities, cash, gold & FX."""
    boot = _request("GET", "/bootstrap")
    fx = boot.get("fx", {}).get("rates", {"GBP": 1.0, "USD": 1.27, "INR": 107.4})
    rate = float(fx.get(currency, 1.0))
    me = boot.get("me", {})
    my_id = str(me.get("user_id", ""))

    def conv(val: float, from_curr: str) -> float:
        fr = float(fx.get(from_curr, 1.0)) or 1.0
        return (val / fr) * rate

    accounts = boot.get("accounts", [])
    if scope == "solo":
        accounts = [a for a in accounts if str(a.get("owner_id", "")) == my_id]

    portfolios = boot.get("unified", {}).get("portfolios", [])
    if scope == "solo":
        portfolios = [p for p in portfolios if str(p.get("owner_id", "")) == my_id]
    visible_pids = {str(p.get("id")) for p in portfolios}

    holdings = [
        h for h in boot.get("unified", {}).get("holdings", []) if str(h.get("portfolio_id")) in visible_pids
    ]
    equities = sum(conv(float(h.get("value", 0.0)), "GBP") for h in holdings)

    buckets: dict[str, float] = {"equities": equities, "cash": 0.0, "property": 0.0, "gold": 0.0, "pension": 0.0}
    liabilities = 0.0
    for a in accounts:
        if a.get("account_class") == "brokerage":
            continue
        v = conv(float(a.get("balance", 0.0)), str(a.get("currency", "GBP")))
        if a.get("classification") == "liability":
            liabilities += v
        else:
            cls = str(a.get("account_class", "cash"))
            if cls in buckets:
                buckets[cls] += v
            else:
                buckets["cash"] += v

    assets = sum(buckets.values())
    return {
        "user": me.get("name"),
        "scope": scope,
        "currency": currency,
        "net_worth": round(assets - liabilities, 2),
        "total_assets": round(assets, 2),
        "total_liabilities": round(liabilities, 2),
        "breakdown": {k: round(v, 2) for k, v in buckets.items()},
        "fx_from_gbp": fx,
        "gold_24k_per_gram": boot.get("commodity_prices", {}).get("gold_24k"),
        "gold_22k_per_gram": boot.get("commodity_prices", {}).get("gold_22k"),
    }


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_accounts(scope: Literal["household", "solo"] = "household") -> list[dict[str, Any]]:
    """List all cash, savings, property, pension, physical gold/silver, and liability accounts."""
    rows = _request("GET", "/accounts", params={"scope": scope})
    return [
        {
            "id": a.get("id"),
            "name": a.get("name"),
            "institution": a.get("institution"),
            "classification": a.get("classification"),
            "account_class": a.get("account_class"),
            "balance": a.get("balance"),
            "currency": a.get("currency"),
            "commodity_type": a.get("commodity_type"),
            "weight_grams": a.get("weight_grams"),
            "updated_at": a.get("updated_at"),
        }
        for a in rows
        if a.get("account_class") != "brokerage"
    ]


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def update_account_balance(
    account_id: str,
    balance: float | None = None,
    weight_grams: float | None = None,
) -> dict[str, Any]:
    """Update the balance of a cash/property/liability account, or weight_grams of a gold account."""
    payload: dict[str, Any] = {}
    if balance is not None:
        payload["balance"] = balance
    if weight_grams is not None:
        payload["weight_grams"] = weight_grams
    if not payload:
        raise ValueError("Provide either balance or weight_grams")
    return _request("PATCH", f"/accounts/{account_id}", json_body=payload)


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_account_ledger(account_id: str, limit: int = 30) -> dict[str, Any]:
    """Fetch recent ledger transactions (transfers, interest, deposits) for a specific account."""
    rows = _request("GET", f"/accounts/{account_id}/transactions")
    total_in = round(sum(float(t.get("amount", 0.0)) for t in rows if float(t.get("amount", 0.0)) > 0), 2)
    total_out = round(
        sum(abs(float(t.get("amount", 0.0))) for t in rows if float(t.get("amount", 0.0)) < 0), 2
    )
    interest = round(
        sum(float(t.get("amount", 0.0)) for t in rows if str(t.get("category", "")).lower() == "interest"),
        2,
    )
    return {
        "account_id": account_id,
        "total_entries": len(rows),
        "total_in": total_in,
        "total_out": total_out,
        "interest_earned": interest,
        "recent": rows[: max(1, min(limit, 100))],
    }


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def log_account_transaction(
    account_id: str,
    amount: float,
    transaction_type: Literal["income", "expense", "transfer_in", "transfer_out"] = "expense",
    category: str = "General",
    description: str = "",
    date: str | None = None,
) -> dict[str, Any]:
    """Log a ledger transaction (income, deposit, withdrawal, interest, debit) onto an account."""
    payload: dict[str, Any] = {
        "amount": amount,
        "transaction_type": transaction_type,
        "category": category,
        "description": description,
    }
    if date:
        payload["date"] = date
    return _request("POST", f"/accounts/{account_id}/transactions", json_body=payload)


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def log_transfer(
    from_account_id: str,
    to_account_id: str,
    amount: float,
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
    note: str = "",
    date: str | None = None,
) -> dict[str, Any]:
    """Transfer money between two accounts (automatically handles cross-currency conversion)."""
    payload: dict[str, Any] = {
        "from_account_id": from_account_id,
        "to_account_id": to_account_id,
        "amount": amount,
        "currency": currency,
        "note": note,
    }
    if date:
        payload["date"] = date
    return _request("POST", "/accounts/transfer", json_body=payload)


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_commodity_prices() -> dict[str, Any]:
    """Get live per-gram spot prices for Physical Gold (24K, 22K, 18K) and Silver in GBP, USD, INR."""
    return _request("GET", "/commodities/prices")


# ── Spending & Rules ──────────────────────────────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_expenses(
    month: str | None = None,
    scope: Literal["household", "solo"] = "household",
    category: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List expenses and refunds (optionally filtered by YYYY-MM month and category) with net totals."""
    params: dict[str, Any] = {"scope": scope}
    if month:
        params["month"] = month
    rows = _request("GET", "/expenses", params=params)
    if category:
        rows = [r for r in rows if str(r.get("category", "")).lower() == category.lower()]
    by_cat: dict[str, float] = {}
    total_gbp = 0.0
    gross_spend_gbp = 0.0
    refunds_gbp = 0.0
    joint_gbp = 0.0
    for r in rows:
        amt = float(r.get("amount_gbp", r.get("amount", 0.0)))
        total_gbp += amt
        if amt > 0:
            gross_spend_gbp += amt
        elif amt < 0:
            refunds_gbp += abs(amt)
        if r.get("is_joint"):
            joint_gbp += amt
        c = str(r.get("category", "Uncategorized"))
        cat_val = round(by_cat.get(c, 0.0) + amt, 2)
        by_cat[c] = 0.0 if cat_val == 0.0 else cat_val
    net_total = round(total_gbp, 2)
    net_joint = round(joint_gbp, 2)
    return {
        "count": len(rows),
        "total_gbp": 0.0 if net_total == 0.0 else net_total,
        "gross_spend_gbp": round(gross_spend_gbp, 2),
        "refunds_gbp": round(refunds_gbp, 2),
        "joint_gbp": 0.0 if net_joint == 0.0 else net_joint,
        "by_category_gbp": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
        "items": rows[: max(1, min(limit, 100))],
    }


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def add_expense(
    merchant: str,
    amount: float,
    category: str = "Uncategorized",
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
    is_joint: bool = True,
    date: str | None = None,
    is_refund: bool = False,
    entry_type: Literal["expense", "credit", "refund"] | None = None,
) -> dict[str, Any]:
    """Log a new household or personal expense — or a refund/credit (negative amount or is_refund=True)."""
    payload: dict[str, Any] = {
        "merchant": merchant,
        "amount": amount,
        "category": category,
        "currency": currency,
        "is_joint": is_joint,
        "is_refund": is_refund,
    }
    if entry_type is not None:
        payload["entry_type"] = entry_type
    if date:
        payload["date"] = date
    return _request("POST", "/expenses", json_body=payload)


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def log_expenses_bulk(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Batch-log multiple expenses and refunds/credits in one call with dedup and auto-categorization.

    Each item: {merchant, amount, date?, category?, currency?, is_joint?, is_refund?, entry_type?}.
    """
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    normalized = []
    for entry in items:
        row: dict[str, Any] = {
            "date": str(entry.get("date") or today),
            "merchant": str(entry["merchant"]).strip(),
            "amount": float(entry["amount"]),
            "currency": str(entry.get("currency") or "GBP"),
            "category": str(entry.get("category") or "Uncategorized").strip() or "Uncategorized",
            "is_joint": bool(entry.get("is_joint", True)),
            "is_refund": bool(entry.get("is_refund", False)),
        }
        if entry.get("entry_type") is not None:
            row["entry_type"] = str(entry["entry_type"])
        normalized.append(row)
    return _request("POST", "/expenses/commit", json_body={"items": normalized})


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def update_expense(
    expense_id: str | None = None,
    items: list[dict[str, Any]] | None = None,
    merchant: str | None = None,
    category: str | None = None,
    amount: float | None = None,
    is_joint: bool | None = None,
    is_refund: bool | None = None,
    entry_type: Literal["expense", "credit", "refund"] | None = None,
    save_rule: bool = False,
) -> dict[str, Any]:
    """Edit/recategorize one expense (`expense_id`) OR 1-50 expenses (`items=[...]`) in one call."""
    if items is not None:
        if not items or len(items) > 50:
            raise ValueError("items must contain 1 to 50 entries")
        return _request("PATCH", "/expenses/batch", json_body={"items": items})

    clean_id = (expense_id or "").strip()
    if not clean_id:
        raise ValueError("Provide expense_id or a non-empty items list (1-50 entries)")
    payload: dict[str, Any] = {"save_rule": save_rule}
    if merchant is not None:
        payload["merchant"] = merchant
    if category is not None:
        payload["category"] = category
    if amount is not None:
        payload["amount"] = amount
    if is_joint is not None:
        payload["is_joint"] = is_joint
    if is_refund is not None:
        payload["is_refund"] = is_refund
    if entry_type is not None:
        payload["entry_type"] = entry_type
    return _request("PATCH", f"/expenses/{quote(clean_id, safe='')}", json_body=payload)


@mcp.tool(annotations=DESTRUCTIVE_ANNOTATIONS)
def delete_expense(
    expense_id: str | None = None,
    expense_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Delete one expense (`expense_id`) or 1-50 expenses (`expense_ids`) idempotently."""
    clean_single = (expense_id or "").strip()
    if not clean_single and not expense_ids:
        raise ValueError("Provide expense_id or a non-empty expense_ids list (1-50 IDs)")
    if expense_ids is not None and (not expense_ids or len(expense_ids) > 50):
        raise ValueError("expense_ids must contain 1 to 50 IDs")
    payload: dict[str, Any] = {}
    if clean_single:
        payload["expense_id"] = clean_single
    if expense_ids is not None:
        payload["expense_ids"] = expense_ids
    return _request("POST", "/expenses/delete", json_body=payload)


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_category_rules() -> list[dict[str, Any]]:
    """List household regex auto-categorization rules for expenses."""
    return _request("GET", "/category-rules")


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def create_category_rule(pattern: str, category: str) -> dict[str, Any]:
    """Create a regex auto-categorization rule (also retro-applies to uncategorized expenses)."""
    return _request("POST", "/category-rules", json_body={"pattern": pattern, "category": category})


# ── Stock Portfolios, Quant Analytics & UK Tax ────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_portfolios(
    currency: Literal["GBP", "USD", "INR"] = "GBP",
    scope: Literal["household", "solo"] = "household",
) -> dict[str, Any]:
    """Get all equity portfolios and live-quoted holdings with unrealized P&L and weights."""
    return _request("GET", "/portfolios/unified", params={"currency": currency, "scope": scope})


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def create_portfolio(name: str, broker: str = "Manual") -> dict[str, Any]:
    """Create a new equity/investment portfolio in Arca so trades and holdings can be tracked."""
    return _request("POST", "/portfolios", json_body={"name": name, "broker": broker})


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_portfolio_analytics(
    portfolio_id: str = "all",
    horizon: Literal["all", "1y"] = "all",
    currency: Literal["GBP", "USD", "INR"] = "GBP",
    scope: Literal["household", "solo"] = "household",
) -> dict[str, Any]:
    """Get institutional quant analytics: TWR vs S&P/NASDAQ/FTSE, XIRR, PME, Sharpe/Sortino, realized P&L, and UK Tax summary."""
    data = _request(
        "GET",
        "/portfolios/unified/analytics",
        params={
            "portfolio_id": portfolio_id,
            "horizon": horizon,
            "currency": currency,
            "scope": scope,
        },
        timeout=30.0,
    )
    # Trim verbose daily chart points to keep LLM context crisp
    data.pop("series", None)
    if "realized" in data and isinstance(data["realized"], dict):
        sells = data["realized"].get("recent_sells", [])
        data["realized"]["recent_sells"] = sells[:20]
    return data


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_uk_tax_summary(
    currency: Literal["GBP", "USD", "INR"] = "GBP",
    scope: Literal["household", "solo"] = "household",
) -> dict[str, Any]:
    """Get current UK Tax Year (6 Apr - 5 Apr) ISA £20k allowance & Taxable CGT £3k summary."""
    return _request("GET", "/tax/uk-summary", params={"currency": currency, "scope": scope})


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_trades(
    portfolio_id: str = "all",
    action: Literal["all", "buy", "sell", "deposit", "dividend"] = "all",
    search: str = "",
    page: int = 1,
    page_size: int = 25,
    currency: Literal["GBP", "USD", "INR"] = "GBP",
    scope: Literal["household", "solo"] = "household",
) -> dict[str, Any]:
    """Fetch paginated BUY, SELL, DEPOSIT, and DIVIDEND trade history across portfolios."""
    return _request(
        "GET",
        "/portfolios/unified/trades",
        params={
            "portfolio_id": portfolio_id,
            "action": action,
            "search": search,
            "page": page,
            "page_size": page_size,
            "currency": currency,
            "scope": scope,
        },
    )


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def record_trade(
    portfolio_id: str,
    trades: list[dict[str, Any]] | None = None,
    action: Literal["buy", "sell", "deposit", "withdraw", "dividend"] | None = None,
    currency: Literal["GBP", "USD", "INR", "EUR"] = "USD",
    ticker: str = "",
    name: str = "",
    shares: float = 0.0,
    price: float = 0.0,
    total: float = 0.0,
    executed_at: str | None = None,
    external_id: str | None = None,
) -> dict[str, Any]:
    """Record one trade OR a batch (`trades=[...]`, up to 100) in a portfolio in a single call.

    Supports optional broker `external_id` (per trade or top-level) for idempotent deduplication.
    """
    if trades is not None:
        if not trades or len(trades) > 100:
            raise ValueError("trades must contain 1 to 100 entries")
        return _request("POST", f"/portfolios/{portfolio_id}/trades/bulk", json_body={"trades": trades})
    if not action:
        raise ValueError("Provide action or a trades array")
    payload: dict[str, Any] = {
        "action": action,
        "ticker": ticker,
        "name": name,
        "shares": shares,
        "price": price,
        "total": total,
        "currency": currency,
    }
    if executed_at:
        payload["executed_at"] = executed_at
    if external_id:
        payload["external_id"] = external_id
    return _request("POST", f"/portfolios/{portfolio_id}/trades", json_body=payload)


@mcp.tool(annotations=DESTRUCTIVE_ANNOTATIONS)
def delete_trade(
    portfolio_id: str,
    trade_id: str | None = None,
    trade_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Delete one trade (`trade_id`) or 1-50 trades (`trade_ids`) and recompute portfolio ledger."""
    if not trade_id and not trade_ids:
        raise ValueError("Provide trade_id or a non-empty trade_ids list (1-50 IDs)")
    if trade_ids is not None and (not trade_ids or len(trade_ids) > 50):
        raise ValueError("trade_ids must contain 1 to 50 IDs")
    payload: dict[str, Any] = {}
    if trade_id is not None:
        payload["trade_id"] = trade_id
    if trade_ids is not None:
        payload["trade_ids"] = trade_ids
    return _request("POST", f"/portfolios/{portfolio_id}/trades/delete", json_body=payload)


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def move_trade(
    source_portfolio_id: str,
    target_portfolio_id: str,
    trade_ids: list[str],
) -> dict[str, Any]:
    """Move 1-50 trades from source_portfolio_id to target_portfolio_id and recompute both."""
    if not trade_ids or len(trade_ids) > 50:
        raise ValueError("trade_ids must contain 1 to 50 IDs")
    if source_portfolio_id.strip() == target_portfolio_id.strip():
        raise ValueError("source_portfolio_id and target_portfolio_id must be different")
    return _request(
        "POST",
        "/portfolios/trades/move",
        json_body={
            "source_portfolio_id": source_portfolio_id,
            "target_portfolio_id": target_portfolio_id,
            "trade_ids": trade_ids,
        },
    )


# ── Goals & Local CSV Importer ────────────────────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_goals() -> list[dict[str, Any]]:
    """List all household financial goals including linked accounts and portfolios."""
    return _request("GET", "/goals")


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def log_goal_contribution(
    goal_id: str,
    amount: float,
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
    note: str = "",
    date: str | None = None,
) -> dict[str, Any]:
    """Record a contribution toward a household financial goal and update its saved amount."""
    payload: dict[str, Any] = {
        "amount": amount,
        "currency": currency,
        "note": note,
    }
    if date:
        payload["date"] = date
    return _request("POST", f"/goals/{goal_id}/contributions", json_body=payload)


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def import_local_csv(
    kind: Literal["account_statement", "broker", "expenses_preview", "expenses_upload"],
    file_path: str,
    target_id: str = "",
    is_joint: bool = False,
    apply_balance: bool = False,
) -> dict[str, Any]:
    """Import a local CSV file (e.g. from ~/Downloads) into Arca.

    - kind='account_statement': HSBC UK / bank CSV into Wealth account ledger (requires target_id=account_id)
    - kind='broker': Trading 212 / Schwab RSU CSV into Invest portfolio (requires target_id=portfolio_id)
    - kind='expenses_preview': Preview Amex/HSBC/Monzo/Revolut CSV before committing to Spend
    - kind='expenses_upload': Directly import Amex/HSBC/Monzo/Revolut CSV into Spend (auto-deduped)
    """
    if kind == "account_statement":
        if not target_id:
            raise ValueError("target_id (account_id) is required for account_statement import")
        return _upload_file(
            f"/accounts/{target_id}/import/csv",
            file_path,
            params={"apply_balance": str(apply_balance).lower()},
        )
    if kind == "broker":
        if not target_id:
            raise ValueError("target_id (portfolio_id) is required for broker CSV import")
        return _upload_file(f"/portfolios/{target_id}/import/csv", file_path)
    if kind == "expenses_preview":
        return _upload_file(
            "/expenses/preview",
            file_path,
            params={"is_joint": str(is_joint).lower()},
        )
    return _upload_file(
        "/expenses/upload",
        file_path,
        params={"is_joint": str(is_joint).lower()},
    )


# ── Second Brain (Unified Knowledge Base) ─────────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def brain_briefing(scope: Literal["household", "solo"] = "household") -> dict[str, Any]:
    """Get a 1-call Second Brain snapshot: pinned memories, open todos, workouts & streaks/PRs."""
    return _request("GET", "/brain/briefing", params={"scope": scope})


@mcp.tool(annotations=RO_ANNOTATIONS)
def brain_search(
    query: str = "",
    type: Literal["memory", "todo", "workout", "note"] | None = None,
    status: Literal["active", "open", "done", "archived"] | None = None,
    tags: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    pinned: bool | None = None,
    scope: Literal["household", "solo"] = "household",
    limit: int = 30,
) -> dict[str, Any]:
    """Search and filter the Second Brain across memories, todos, workouts, and notes."""
    params: dict[str, Any] = {"scope": scope, "limit": max(1, min(limit, 100))}
    if query:
        params["q"] = query
    if type:
        params["type"] = type
    if status:
        params["status"] = status
    if tags:
        params["tags"] = ",".join(tags)
    if date_from:
        params["date_from"] = date_from
    if date_to:
        params["date_to"] = date_to
    if pinned is not None:
        params["pinned"] = str(pinned).lower()
    return _request("GET", "/brain/items", params=params)


def _brain_upsert_one(entry: dict[str, Any]) -> dict[str, Any]:
    item_id = entry.get("id")
    if item_id:
        patch = {
            k: entry[k]
            for k in (
                "type",
                "title",
                "content",
                "status",
                "date",
                "pinned",
                "tags",
                "search_keywords",
                "visibility",
                "metadata",
            )
            if k in entry and entry[k] is not None
        }
        return _request("PATCH", f"/brain/items/{item_id}", json_body=patch)

    title = str(entry.get("title") or "").strip()
    if not title:
        raise ValueError("title is required when creating a new Second Brain item")
    payload: dict[str, Any] = {
        "type": entry.get("type") or "memory",
        "title": title,
        "content": entry.get("content") or "",
        "pinned": bool(entry.get("pinned", False)),
        "tags": entry.get("tags") or [],
        "search_keywords": entry.get("search_keywords") or [],
        "visibility": entry.get("visibility") or "solo",
        "source": "cli",
        "metadata": entry.get("metadata") or {},
    }
    if entry.get("status"):
        payload["status"] = entry["status"]
    if entry.get("date"):
        payload["date"] = entry["date"]
    return _request("POST", "/brain/items", json_body=payload)


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def brain_upsert(
    items: list[dict[str, Any]] | None = None,
    id: str | None = None,
    type: Literal["memory", "todo", "workout", "note"] = "memory",
    title: str | None = None,
    content: str | None = None,
    status: Literal["active", "open", "done", "archived"] | None = None,
    date: str | None = None,
    pinned: bool | None = None,
    tags: list[str] | None = None,
    search_keywords: list[str] | None = None,
    visibility: Literal["solo", "household"] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create or partially update one OR a batch (`items=[...]`) of Second Brain items."""
    if items is not None:
        if not items or len(items) > 50:
            raise ValueError("items must contain 1 to 50 entries")
        saved = [_brain_upsert_one(entry) for entry in items]
        return {"count": len(saved), "items": saved}
    return _brain_upsert_one(
        {
            "id": id,
            "type": type,
            "title": title,
            "content": content,
            "status": status,
            "date": date,
            "pinned": pinned,
            "tags": tags,
            "search_keywords": search_keywords,
            "visibility": visibility,
            "metadata": metadata,
        }
    )


@mcp.tool(annotations=DESTRUCTIVE_ANNOTATIONS)
def brain_delete(id: str) -> dict[str, Any]:
    """Permanently delete a Second Brain item by id."""
    return _request("DELETE", f"/brain/items/{id}")


# ── Zero-Knowledge Password Vault (Write-Only Sealed Boxes) ──────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def vault_list_labels() -> dict[str, Any]:
    """List non-secret labels and IDs in the user's Password Vault (zero secrets returned)."""
    return _request("GET", "/vault/labels")


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def vault_upsert(
    items: list[dict[str, Any]] | None = None,
    label: str | None = None,
    password: str | None = None,
    username: str = "",
    url: str = "",
    category: str = "Login",
    notes: str = "",
    id: str | None = None,
) -> dict[str, Any]:
    """Write-only sealed encryption into the Password Vault (single or batch `items=[...]`)."""
    if items is not None:
        if not items or len(items) > 50:
            raise ValueError("items must contain 1 to 50 credentials")
        normalized = [
            {
                "label": str(e["label"]),
                "password": str(e["password"]),
                "username": str(e.get("username") or ""),
                "url": str(e.get("url") or ""),
                "category": str(e.get("category") or "Login"),
                "notes": str(e.get("notes") or ""),
                "source": "cli",
                **({"id": str(e["id"])} if e.get("id") else {}),
            }
            for e in items
        ]
        return _request("POST", "/vault/seal/bulk", json_body={"items": normalized})

    if not label or not password:
        raise ValueError("Provide label and password, or an items array for batch sealing")
    payload: dict[str, Any] = {
        "label": label,
        "password": password,
        "username": username,
        "url": url,
        "category": category,
        "notes": notes,
        "source": "cli",
    }
    if id:
        payload["id"] = id
    return _request("POST", "/vault/seal", json_body=payload)


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_tracked_portfolios(slug: str | None = None) -> dict[str, Any]:
    """Get tracked Wisdom Hatch portfolios (Akshat US Portfolio & Smart SIP), allocation diffs, and overlap vs your live holdings."""
    params: dict[str, Any] = {}
    if slug:
        params["slug"] = slug
    return _request("GET", "/trackers", params=params)


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_research_brief(
    ticker: str = "",
    q: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """Single-call investment research dossier combining your holdings, tracked Wisdom Hatch allocations/diffs, and WhatsApp research notes/charts."""
    return _request(
        "GET",
        "/research/brief",
        params={"ticker": ticker, "q": q, "limit": limit},
    )


@mcp.tool(annotations=RO_ANNOTATIONS)
def brain_synthesis_inbox(
    include_recent_days: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    """Fetch unsynthesized raw captures (WhatsApp forwards, charts, daily dumps) + existing distilled dossiers + synthesis playbook."""
    return _request(
        "GET",
        "/brain/synthesis-inbox",
        params={"include_recent_days": include_recent_days, "limit": limit},
    )


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def brain_commit_synthesis(
    upserts: list[dict[str, Any]] | None = None,
    archive_raw_ids: list[str] | None = None,
    prune_noise_ids: list[str] | None = None,
    summary: str = "",
) -> dict[str, Any]:
    """Atomically upsert distilled Second Brain dossiers/todos and archive/prune processed raw captures in one call."""
    return _request(
        "POST",
        "/brain/synthesis-commit",
        json_body={
            "upserts": upserts or [],
            "archive_raw_ids": archive_raw_ids or [],
            "prune_noise_ids": prune_noise_ids or [],
            "summary": summary,
            "source": "cli",
        },
    )


# ── Autonomous Feature Dev Jobs ──────────────────────────────────────────────


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def request_arca_feature(
    title: str,
    description: str,
    rationale: str = "",
    acceptance_criteria: list[str] | None = None,
    scope: list[Literal["backend", "frontend", "mcp", "infra", "docs", "worker"]] | None = None,
    mode: Literal["plan_first", "auto_pr"] = "plan_first",
    priority: Literal["low", "medium", "high"] = "medium",
    allow_protected_paths: bool = False,
) -> dict[str, Any]:
    """Queue a new feature or fix for Arca's autonomous worker (plan_first or auto_pr)."""
    return _request(
        "POST",
        "/dev/jobs",
        json_body={
            "title": title,
            "description": description,
            "rationale": rationale,
            "acceptance_criteria": acceptance_criteria or [],
            "scope": scope or ["backend", "frontend"],
            "mode": mode,
            "priority": priority,
            "allow_protected_paths": allow_protected_paths,
            "source": "cli",
        },
    )


@mcp.tool(annotations=RO_ANNOTATIONS)
def list_feature_requests(
    job_id: str | None = None,
    status: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """List Arca feature jobs, or pass job_id to inspect a job's full plan, PR link & audit log."""
    clean_job_id = (job_id or "").strip()
    if clean_job_id:
        return _request("GET", f"/dev/jobs/{quote(clean_job_id, safe='')}")
    params: dict[str, Any] = {"limit": max(1, min(limit, 50))}
    if status:
        params["status"] = status
    return _request("GET", "/dev/jobs", params=params)


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def manage_feature_request(
    job_id: str,
    action: Literal["approve", "request_revision", "cancel", "requeue", "complete"],
    comment: str = "",
    allow_protected_paths: bool | None = None,
) -> dict[str, Any]:
    """Approve, request a revision, requeue, cancel, or complete a feature job."""
    clean_job_id = job_id.strip()
    if not clean_job_id:
        raise ValueError("job_id is required")
    payload: dict[str, Any] = {"action": action, "comment": comment}
    if allow_protected_paths is not None:
        payload["allow_protected_paths"] = allow_protected_paths
    return _request("POST", f"/dev/jobs/{quote(clean_job_id, safe='')}/action", json_body=payload)


# ── Goal Mind Map (Living Goal Graph & Telemetry Lens) ────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_goal_map(
    scope: Literal["household", "solo"] = "household",
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
    lens: Literal["telemetry", "focus", "alignment"] = "telemetry",
) -> dict[str, Any]:
    """Get the live-resolved Goal Mind Map (core -> pillar -> milestone -> leaf) and pillar health."""
    return _request(
        "GET",
        "/goal-map",
        params={"scope": scope, "currency": currency, "lens": lens},
    )


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def upsert_goal_node(
    nodes: list[dict[str, Any]] | None = None,
    id: str | None = None,
    tier: Literal["core", "pillar", "milestone", "leaf"] | None = None,
    parent_id: str | None = None,
    title: str | None = None,
    description: str | None = None,
    status: Literal["active", "completed", "paused", "archived"] | None = None,
    visibility: Literal["solo", "household"] | None = None,
    due_date: str | None = None,
    sort_order: int | None = None,
    color: str | None = None,
    binding: dict[str, Any] | None = None,
    likely_failure_point: str | None = None,
    recovery_rule: str | None = None,
    friction_level: Literal["low", "medium", "high"] | None = None,
    scheduled_date: str | None = None,
    estimated_sprints: int | None = None,
    pillar_state: Literal["active", "maintenance", "archived"] | None = None,
    indicator_type: Literal["lagging", "leading", "unclassified"] | None = None,
    demote_pillar_id: str | None = None,
    override_rationale: str | None = None,
    clear_binding: bool = False,
) -> dict[str, Any]:
    """Create or update one Goal Mind Map node OR a batch (`nodes=[...]`, 1-25 nodes) with live bindings & Porter gate controls."""
    if nodes is not None:
        if not nodes or len(nodes) > 25:
            raise ValueError("nodes must contain 1 to 25 entries")
        return _request("POST", "/goal-map/nodes/batch", json_body={"nodes": nodes})

    clean_id = (id or "").strip()
    if clean_id:
        patch: dict[str, Any] = {}
        if tier is not None:
            patch["tier"] = tier
        if parent_id is not None:
            patch["parent_id"] = parent_id
        if title is not None:
            patch["title"] = title
        if description is not None:
            patch["description"] = description
        if status is not None:
            patch["status"] = status
        if visibility is not None:
            patch["visibility"] = visibility
        if due_date is not None:
            patch["due_date"] = due_date
        if sort_order is not None:
            patch["sort_order"] = sort_order
        if color is not None:
            patch["color"] = color
        if likely_failure_point is not None:
            patch["likely_failure_point"] = likely_failure_point
        if recovery_rule is not None:
            patch["recovery_rule"] = recovery_rule
        if friction_level is not None:
            patch["friction_level"] = friction_level
        if scheduled_date is not None:
            patch["scheduled_date"] = scheduled_date
        if estimated_sprints is not None:
            patch["estimated_sprints"] = estimated_sprints
        if pillar_state is not None:
            patch["pillar_state"] = pillar_state
        if indicator_type is not None:
            patch["indicator_type"] = indicator_type
        if demote_pillar_id is not None:
            patch["demote_pillar_id"] = demote_pillar_id
        if override_rationale is not None:
            patch["override_rationale"] = override_rationale
        if clear_binding:
            patch["binding"] = None
        elif binding is not None:
            patch["binding"] = binding
        return _request("PATCH", f"/goal-map/nodes/{quote(clean_id, safe='')}", json_body=patch)

    clean_title = (title or "").strip()
    if not tier or not clean_title:
        raise ValueError("Provide tier and title when creating a new goal node, or a nodes array")
    payload: dict[str, Any] = {
        "tier": tier,
        "title": clean_title,
        "description": description or "",
        "status": status or "active",
        "visibility": visibility or "solo",
        "sort_order": sort_order if sort_order is not None else 0,
    }
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if due_date is not None:
        payload["due_date"] = due_date
    if color is not None:
        payload["color"] = color
    if likely_failure_point is not None:
        payload["likely_failure_point"] = likely_failure_point
    if recovery_rule is not None:
        payload["recovery_rule"] = recovery_rule
    if friction_level is not None:
        payload["friction_level"] = friction_level
    if scheduled_date is not None:
        payload["scheduled_date"] = scheduled_date
    if estimated_sprints is not None:
        payload["estimated_sprints"] = estimated_sprints
    if pillar_state is not None:
        payload["pillar_state"] = pillar_state
    if indicator_type is not None:
        payload["indicator_type"] = indicator_type
    if demote_pillar_id is not None:
        payload["demote_pillar_id"] = demote_pillar_id
    if override_rationale is not None:
        payload["override_rationale"] = override_rationale
    if binding is not None:
        payload["binding"] = binding
    return _request("POST", "/goal-map/nodes", json_body=payload)


@mcp.tool(annotations=DESTRUCTIVE_ANNOTATIONS)
def delete_goal_node(node_id: str, cascade: bool = False) -> dict[str, Any]:
    """Delete a Goal Mind Map node (returns 409 if it has children unless cascade=True)."""
    clean_id = node_id.strip()
    if not clean_id:
        raise ValueError("node_id is required")
    return _request(
        "DELETE",
        f"/goal-map/nodes/{quote(clean_id, safe='')}",
        params={"cascade": str(cascade).lower()},
    )


# ── Huberman Neuroscience & Focus Execution Layer ─────────────────────────────


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def log_focus_sprint(
    node_id: str,
    duration_minutes: int,
    planned_minutes: int = 90,
    date: str | None = None,
    status: Literal["completed", "aborted"] = "completed",
    effort_rpe: int | None = None,
    friction_note: str = "",
    mark_leaf_done: bool = False,
) -> dict[str, Any]:
    """Log an ultradian focus sprint linked to a Leaf Node with optional RPE/friction reflection."""
    clean_id = node_id.strip()
    if not clean_id:
        raise ValueError("node_id is required")
    if duration_minutes < 1 or duration_minutes > 240:
        raise ValueError("duration_minutes must be between 1 and 240")
    payload: dict[str, Any] = {
        "node_id": clean_id,
        "duration_minutes": duration_minutes,
        "planned_minutes": planned_minutes,
        "status": status,
        "friction_note": friction_note,
        "mark_leaf_done": mark_leaf_done,
    }
    if date is not None and date.strip():
        payload["date"] = date.strip()
    if effort_rpe is not None:
        payload["effort_rpe"] = effort_rpe
    return _request("POST", "/focus/sprints", json_body=payload)


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_focus_telemetry(
    days: int = 14,
    target_date: str | None = None,
    scope: Literal["solo", "household"] = "solo",
) -> dict[str, Any]:
    """Read Huberman focus telemetry, friction logs, peak focus hours, and ultradian overload nudges."""
    clamped_days = max(1, min(90, days))
    params: dict[str, Any] = {"days": clamped_days, "scope": scope}
    if target_date is not None and target_date.strip():
        params["target_date"] = target_date.strip()
    return _request("GET", "/focus/telemetry", params=params)


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def update_milestone_premortem(
    node_id: str,
    likely_failure_point: str,
    recovery_rule: str,
) -> dict[str, Any]:
    """Update the Foreshadowing Failure Protocol (Pre-Mortem) on a Milestone Node."""
    clean_id = node_id.strip()
    if not clean_id:
        raise ValueError("node_id is required")
    return _request(
        "PATCH",
        f"/goal-map/nodes/{quote(clean_id, safe='')}/premortem",
        json_body={
            "likely_failure_point": likely_failure_point,
            "recovery_rule": recovery_rule,
        },
    )


# ── HBR Strategy, Alignment Lens & Quarterly Executive Reviews ──────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def get_goal_alignment_audit(
    scope: Literal["household", "solo"] = "household",
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
) -> dict[str, Any]:
    """Run HBR strategic alignment audit: Porter pillar allocation, unwired lagging milestones & orphan todos."""
    return _request(
        "GET",
        "/goal-map/alignment-audit",
        params={"scope": scope, "currency": currency},
    )


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def resolve_orphan_todo(
    brain_item_id: str,
    action: Literal["link", "defer", "archive"],
    goal_node_id: str | None = None,
    defer_days: int = 7,
    defer_until: str | None = None,
) -> dict[str, Any]:
    """Link an orphan Second Brain todo to a Goal Mind Map node, defer it, or archive/prune it."""
    clean_id = brain_item_id.strip()
    if not clean_id:
        raise ValueError("brain_item_id is required")
    if action == "link" and not (goal_node_id and goal_node_id.strip()):
        raise ValueError("goal_node_id is required when action='link'")
    payload: dict[str, Any] = {
        "action": action,
        "defer_days": max(1, min(180, defer_days)),
    }
    if goal_node_id and goal_node_id.strip():
        payload["goal_node_id"] = goal_node_id.strip()
    if defer_until and defer_until.strip():
        payload["defer_until"] = defer_until.strip()
    return _request(
        "POST",
        f"/goal-map/orphans/{quote(clean_id, safe='')}/resolve",
        json_body=payload,
    )


@mcp.tool(annotations=WRITE_ANNOTATIONS)
def generate_executive_review(
    quarter: str | None = None,
    scope: Literal["household", "solo"] = "household",
    currency: Literal["GBP", "USD", "INR", "EUR"] = "GBP",
    stagnant_days: int = 30,
    save_to_brain: bool = False,
) -> dict[str, Any]:
    """Generate a Quarterly Double-Loop Executive Review memo and optionally save it to Second Brain."""
    payload: dict[str, Any] = {
        "scope": scope,
        "currency": currency,
        "stagnant_days": max(7, min(180, stagnant_days)),
        "save_to_brain": save_to_brain,
    }
    if quarter and quarter.strip():
        payload["quarter"] = quarter.strip().upper()
    return _request("POST", "/goal-map/reviews/generate", json_body=payload)


# ── Arca Document Hub (S3 + Facts-First Index) ────────────────────────────────


@mcp.tool(annotations=RO_ANNOTATIONS)
def docs_search(
    query: str = "",
    owner: str | None = None,
    category: str | None = None,
    tax_year: str | None = None,
    packet: str | None = None,
    include_expired: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    """BM25 keyword + facet search over the family Document Hub returning inline facts."""
    params: dict[str, Any] = {
        "mcp_mode": "true",
        "include_expired": str(include_expired).lower(),
        "limit": max(1, min(limit, 50)),
    }
    if query.strip():
        params["q"] = query.strip()
    if owner and owner.strip():
        params["owner"] = owner.strip()
    if category and category.strip():
        params["category"] = category.strip()
    if tax_year and tax_year.strip():
        params["tax_year"] = tax_year.strip()
    if packet and packet.strip():
        params["packet"] = packet.strip()
    return _request("GET", "/documents", params=params)


@mcp.tool(annotations=RO_ANNOTATIONS)
def docs_get_brief(
    owner: str | None = None,
    packet: str | None = None,
    topic: str | None = None,
    include_expired: bool = False,
) -> dict[str, Any]:
    """Single-call aggregated dossier across matching documents with facts & 15-min S3 URLs."""
    params: dict[str, Any] = {"include_expired": str(include_expired).lower()}
    if owner and owner.strip():
        params["owner"] = owner.strip()
    if packet and packet.strip():
        params["packet"] = packet.strip()
    if topic and topic.strip():
        params["topic"] = topic.strip()
    return _request("GET", "/documents/brief", params=params)


@mcp.tool(annotations=RO_ANNOTATIONS)
def docs_expiring(
    days: int = 90,
    owner: str | None = None,
) -> dict[str, Any]:
    """List active family documents expiring within N days (default 90) or already expired."""
    params: dict[str, Any] = {"days": max(1, min(days, 730))}
    if owner and owner.strip():
        params["owner"] = owner.strip()
    return _request("GET", "/documents/expiring", params=params)


@mcp.tool(annotations=WRITE_IDEMPOTENT_ANNOTATIONS)
def docs_upsert_metadata(
    doc_id: str,
    title: str | None = None,
    owner: str | None = None,
    category: str | None = None,
    tax_year: str | None = None,
    lifecycle: Literal["active", "expiring_soon", "expired", "archived"] | None = None,
    issuer: str | None = None,
    issue_date: str | None = None,
    expiry_date: str | None = None,
    packets: list[str] | None = None,
    facts: dict[str, Any] | list[dict[str, Any]] | None = None,
    replace_facts: bool = False,
    summary: str | None = None,
    search_keywords: list[str] | None = None,
    sensitivity: Literal["mcp_readable", "mcp_masked", "vault_only"] | None = None,
    pinned_wallet: bool | None = None,
    verified: bool | None = None,
) -> dict[str, Any]:
    """Patch Document Hub facts, facets, packets, expiry_date, sensitivity, or search_keywords."""
    clean_id = doc_id.strip()
    if not clean_id:
        raise ValueError("doc_id is required")
    payload: dict[str, Any] = {"replace_facts": replace_facts}
    if title is not None:
        payload["title"] = title
    if owner is not None:
        payload["owner"] = owner
    if category is not None:
        payload["category"] = category
    if tax_year is not None:
        payload["tax_year"] = tax_year
    if lifecycle is not None:
        payload["lifecycle"] = lifecycle
    if issuer is not None:
        payload["issuer"] = issuer
    if issue_date is not None:
        payload["issue_date"] = issue_date
    if expiry_date is not None:
        payload["expiry_date"] = expiry_date
    if packets is not None:
        payload["packets"] = packets
    if facts is not None:
        if isinstance(facts, list):
            payload["facts"] = {
                str(e["key"]).strip(): e.get("value", "")
                for e in facts
                if isinstance(e, dict) and e.get("key")
            }
        else:
            payload["facts"] = dict(facts)
    if summary is not None:
        payload["summary"] = summary
    if search_keywords is not None:
        payload["search_keywords"] = search_keywords
    if sensitivity is not None:
        payload["sensitivity"] = sensitivity
    if pinned_wallet is not None:
        payload["pinned_wallet"] = pinned_wallet
    if verified is not None:
        payload["verified"] = verified
    return _request("PATCH", f"/documents/{quote(clean_id, safe='')}", json_body=payload)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
