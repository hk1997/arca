import csv
import io
import re
from datetime import UTC, datetime
from typing import Any


def clean_ticker(raw_ticker: str) -> str:
    if not raw_ticker:
        return ""
    cleaned = re.sub(r"_US_EQ$|_EQ$", "", raw_ticker.strip())
    return cleaned.upper()


def _parse_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    cleaned = re.sub(r"[^0-9.\-]", "", str(value).strip())
    if not cleaned:
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _parse_iso_date(raw: str) -> str:
    text = (raw or "").strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(text[:19], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return datetime.now(UTC).strftime("%Y-%m-%d")


def parse_bank_expenses_csv(content: str) -> list[dict[str, Any]]:
    """Parse generic bank/card CSV statements into normalized expense rows."""
    if not content.strip():
        return []

    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not reader.fieldnames:
        return []

    col_map: dict[str, str] = {}
    for col in reader.fieldnames:
        low = col.strip().lower()
        if low in ("date", "transaction date", "posted date", "time"):
            col_map.setdefault("date", col)
        elif low in ("description", "merchant", "name", "payee", "details", "narrative"):
            col_map.setdefault("merchant", col)
        elif low in ("amount", "value", "debit", "money out", "gbp", "total"):
            col_map.setdefault("amount", col)
        elif low in ("category",):
            col_map.setdefault("category", col)
        elif low in ("currency",):
            col_map.setdefault("currency", col)

    raw_entries: list[tuple[dict[str, Any], float]] = []
    has_negative = False
    has_positive = False
    for row in reader:
        merchant = (row.get(col_map.get("merchant", "")) or "").strip()
        raw_amount = _parse_float(row.get(col_map.get("amount", "")))
        if not merchant or raw_amount == 0:
            continue
        if raw_amount < 0:
            has_negative = True
        else:
            has_positive = True
        raw_entries.append((row, raw_amount))

    # If the statement uses signed amounts (negative = spend, positive = refund/salary credit),
    # skip positive inflows/refunds so they are not counted as expenses.
    mixed_sign = has_negative and has_positive

    rows: list[dict[str, Any]] = []
    for row, raw_amount in raw_entries:
        if mixed_sign and raw_amount > 0:
            continue
        date_str = _parse_iso_date(row.get(col_map.get("date", "")) or "")
        rows.append(
            {
                "date": date_str,
                "month": date_str[:7],
                "merchant": (row.get(col_map.get("merchant", "")) or "").strip(),
                "amount": abs(raw_amount),
                "currency": (row.get(col_map.get("currency", "")) or "GBP").strip().upper()[:3]
                or "GBP",
                "category": (row.get(col_map.get("category", "")) or "").strip(),
            }
        )
    return rows


def parse_broker_csv(content: str) -> list[dict[str, Any]]:
    """Parse Trading 212, Schwab RSU, or generic broker transaction CSVs."""
    if not content.strip():
        return []

    lines = content.lstrip("\ufeff").splitlines()
    start_idx = 0
    for idx, line in enumerate(lines[:20]):
        low = line.lower()
        if any(k in low for k in ("ticker", "symbol", "action", "release date")):
            start_idx = idx
            break

    reader = csv.DictReader(lines[start_idx:])
    if not reader.fieldnames:
        return []

    fmap: dict[str, str] = {}
    for col in reader.fieldnames:
        low = col.strip().lower()
        if low in ("action", "type", "transaction type", "event"):
            fmap.setdefault("action", col)
        elif low in ("ticker", "symbol", "instrument"):
            fmap.setdefault("ticker", col)
        elif low in ("no. of shares", "quantity", "shares", "net shares", "release quantity"):
            if "shares" not in fmap or low == "net shares":
                fmap["shares"] = col
        elif low in ("price / share", "price", "fairmarketvalueprice", "fmv"):
            fmap.setdefault("price", col)
        elif low in ("time", "time (utc)", "date", "release date", "transaction date"):
            fmap.setdefault("date", col)
        elif low in ("name", "description"):
            fmap.setdefault("name", col)
        elif low in ("currency (price / share)", "currency"):
            fmap.setdefault("currency", col)
        elif low in ("currency (total)",):
            fmap.setdefault("total_currency", col)
        elif low in ("result", "realized p&l"):
            fmap.setdefault("result", col)
        elif low in ("total", "net amount", "amount"):
            fmap.setdefault("total", col)
        elif low in ("id", "transaction id", "reference"):
            fmap.setdefault("external_id", col)

    txns: list[dict[str, Any]] = []
    for row in reader:
        action = (row.get(fmap.get("action", "")) or "Market buy").strip()
        low_act = action.lower()
        total_val = _parse_float(row.get(fmap.get("total", "")))

        # Capture cash deposits & withdrawals (Trading 212 rows have empty Ticker & Shares)
        if "deposit" in low_act or "withdraw" in low_act:
            if abs(total_val) <= 0:
                continue
            tot_curr = (
                row.get(fmap.get("total_currency", ""))
                or row.get(fmap.get("currency", ""))
                or "GBP"
            ).strip().upper()
            txns.append(
                {
                    "external_id": (row.get(fmap.get("external_id", "")) or "").strip(),
                    "action": action,
                    "ticker": "CASH",
                    "name": action,
                    "shares": 0.0,
                    "price": 0.0,
                    "currency": tot_curr if tot_curr in ("GBP", "USD", "INR", "EUR") else "GBP",
                    "result": 0.0,
                    "total": abs(total_val),
                    "executed_at": _parse_iso_date(row.get(fmap.get("date", "")) or ""),
                }
            )
            continue

        ticker = clean_ticker(row.get(fmap.get("ticker", "")) or "")
        shares = abs(_parse_float(row.get(fmap.get("shares", ""))))
        if not ticker or shares <= 0:
            continue
        price = _parse_float(row.get(fmap.get("price", "")))
        raw_curr = (row.get(fmap.get("currency", "")) or "USD").strip()
        if raw_curr in ("GBX", "GBp"):
            price = price / 100.0
            raw_curr = "GBP"
        norm_curr = raw_curr.upper()
        txns.append(
            {
                "external_id": (row.get(fmap.get("external_id", "")) or "").strip(),
                "action": action,
                "ticker": ticker,
                "name": (row.get(fmap.get("name", "")) or ticker).strip(),
                "shares": shares,
                "price": price,
                "currency": norm_curr if norm_curr in ("GBP", "USD", "INR", "EUR") else "USD",
                "result": _parse_float(row.get(fmap.get("result", ""))),
                "total": total_val,
                "executed_at": _parse_iso_date(row.get(fmap.get("date", "")) or ""),
            }
        )
    return txns


def compute_holdings_from_txns(txns: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Compute weighted-average holdings & realized P&L from ordered broker transactions."""
    positions: dict[str, dict[str, Any]] = {}
    realized_pnl = 0.0

    for tx in sorted(txns, key=lambda x: x.get("executed_at", "")):
        action = str(tx.get("action", "")).lower()
        if "deposit" in action or "withdraw" in action or "split" in action:
            continue
        ticker = str(tx["ticker"]).upper()
        shares = float(tx["shares"])
        price = float(tx["price"])
        pos = positions.setdefault(
            ticker,
            {
                "ticker": ticker,
                "name": tx.get("name") or ticker,
                "shares": 0.0,
                "total_cost": 0.0,
                "currency": tx.get("currency") or "USD",
            },
        )

        if "sell" in action:
            if pos["shares"] > 0:
                avg_cost = pos["total_cost"] / pos["shares"]
                sold = min(shares, pos["shares"])
                pnl = float(tx.get("result") or 0.0) or (price - avg_cost) * sold
                realized_pnl += pnl
                pos["shares"] -= sold
                pos["total_cost"] = max(0.0, pos["shares"] * avg_cost)
        elif "dividend" in action:
            realized_pnl += float(tx.get("result") or 0.0)
        else:
            pos["shares"] += shares
            pos["total_cost"] += shares * price

    holdings: list[dict[str, Any]] = []
    for pos in positions.values():
        if pos["shares"] > 1e-6:
            market = (
                "UK"
                if pos["ticker"].endswith(".L")
                else "IN"
                if pos["ticker"].endswith(".NS")
                else "US"
            )
            holdings.append(
                {
                    "ticker": pos["ticker"],
                    "name": pos["name"],
                    "shares": round(pos["shares"], 6),
                    "avg_cost": round(pos["total_cost"] / pos["shares"], 4),
                    "currency": pos["currency"],
                    "market": market,
                    "sector": "Equity",
                }
            )
    return holdings, round(realized_pnl, 2)
