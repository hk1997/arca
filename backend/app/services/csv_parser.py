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


_HSBC_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")


def _classify_hsbc_description(raw_desc: str, signed_amount: float) -> tuple[str, str, str]:
    """Classify HSBC UK transaction description into (clean_desc, tx_type, category)."""
    desc = " ".join(raw_desc.strip().split())
    upper = desc.upper()

    # Interest credits (e.g. "GROSS INTEREST TO 31OCT2026 INT", "ADDED GROSS INT INT")
    if "INTEREST" in upper or "GROSS INT" in upper or upper.endswith(" INT"):
        cleaned = re.sub(r"\s+INT$", "", desc, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s+INT$", "", cleaned, flags=re.IGNORECASE).strip()
        return cleaned.title() if cleaned.isupper() else cleaned, "income", "Interest"

    # Internal / Internet / Mobile transfers (e.g. "401664 71794124 INTERNET TRANSFER TFR")
    if "TRANSFER" in upper or upper.endswith(" TFR"):
        tx_type = "transfer_in" if signed_amount >= 0 else "transfer_out"
        cleaned = re.sub(r"\s+TFR$", "", desc, flags=re.IGNORECASE).strip()
        m = re.match(r"^(\d{6}\s+\d{8})\s+(.*)$", cleaned)
        if m:
            label = m.group(2).title() if m.group(2).isupper() else m.group(2)
            cleaned = f"{label} ({m.group(1)})"
        elif cleaned.isupper():
            cleaned = cleaned.title()
        return cleaned, tx_type, "Transfer"

    # Credits / Salary / Faster payments in
    if upper.endswith(" CR") and signed_amount > 0:
        cleaned = re.sub(r"\s+CR$", "", desc, flags=re.IGNORECASE).strip()
        return cleaned, "income", "Income"

    # Standing orders, Direct Debits, Bill payments, ATM, Card (VIS / ))) )
    if upper.endswith(" DD"):
        cleaned = re.sub(r"\s+DD$", "", desc, flags=re.IGNORECASE).strip()
        return cleaned, "expense" if signed_amount < 0 else "income", "Direct Debit"
    if upper.endswith(" SO"):
        cleaned = re.sub(r"\s+SO$", "", desc, flags=re.IGNORECASE).strip()
        return cleaned, "expense" if signed_amount < 0 else "income", "Standing Order"
    if upper.endswith(" BP"):
        cleaned = re.sub(r"\s+BP$", "", desc, flags=re.IGNORECASE).strip()
        return cleaned, "expense" if signed_amount < 0 else "income", "Bill Payment"
    if upper.endswith(" ATM"):
        cleaned = re.sub(r"\s+ATM$", "", desc, flags=re.IGNORECASE).strip()
        return cleaned, "expense" if signed_amount < 0 else "income", "Cash"

    cleaned = re.sub(r"\s+(VIS|\)\)\)|DR)$", "", desc, flags=re.IGNORECASE).strip()
    tx_type = "income" if signed_amount >= 0 else "expense"
    return cleaned, tx_type, "Income" if signed_amount >= 0 else "General"


def _is_headerless_hsbc_rows(raw_rows: list[list[str]]) -> bool:
    """Detect HSBC UK headerless 3-column CSV: [DD/MM/YYYY, Description, Signed Amount]."""
    non_empty = [r for r in raw_rows if any(c.strip() for c in r)]
    if not non_empty:
        return False
    first = non_empty[0]
    if len(first) < 3:
        return False
    date_ok = bool(_HSBC_DATE_RE.match(first[0].strip()))
    amt_str = first[2].strip()
    amt_ok = bool(re.match(r"^[+-]?[\d,]+(\.\d+)?$", amt_str))
    return date_ok and amt_ok


def parse_bank_statement_csv(
    content: str,
    default_currency: str = "GBP",
) -> list[dict[str, Any]]:
    """Parse bank account statements (HSBC UK headerless 3-col or standard headered CSVs).

    Preserves signed amounts, transfers, interest, income, and debits for Account Ledger import.
    """
    if not content.strip():
        return []

    cleaned_content = content.lstrip("\ufeff")
    raw_rows = list(csv.reader(io.StringIO(cleaned_content)))
    if not raw_rows:
        return []

    results: list[dict[str, Any]] = []
    if _is_headerless_hsbc_rows(raw_rows):
        for r in raw_rows:
            if len(r) < 3 or not r[0].strip():
                continue
            raw_date, raw_desc, raw_amt = r[0].strip(), r[1].strip(), r[2].strip()
            if not _HSBC_DATE_RE.match(raw_date):
                continue
            signed = _parse_float(raw_amt)
            if not raw_desc or signed == 0.0:
                continue
            iso_date = _parse_iso_date(raw_date)
            clean_desc, tx_type, cat = _classify_hsbc_description(raw_desc, signed)
            results.append(
                {
                    "date": iso_date,
                    "month": iso_date[:7],
                    "description": clean_desc,
                    "raw_description": raw_desc,
                    "amount": round(signed, 2),
                    "transaction_type": tx_type,
                    "category": cat,
                    "currency": default_currency.upper(),
                }
            )
        return results

    # Fallback: standard headered bank statement CSV
    reader = csv.DictReader(io.StringIO(cleaned_content))
    if not reader.fieldnames:
        return []

    col_map: dict[str, str] = {}
    for col in reader.fieldnames:
        low = col.strip().lower()
        if low in ("date", "transaction date", "posted date", "time"):
            col_map.setdefault("date", col)
        elif low in ("description", "merchant", "name", "payee", "details", "narrative"):
            col_map.setdefault("description", col)
        elif low in ("amount", "value", "gbp", "total"):
            col_map.setdefault("amount", col)
        elif low in ("debit", "money out", "paid out"):
            col_map.setdefault("debit", col)
        elif low in ("credit", "money in", "paid in"):
            col_map.setdefault("credit", col)
        elif low in ("category",):
            col_map.setdefault("category", col)
        elif low in ("currency",):
            col_map.setdefault("currency", col)

    for row in reader:
        raw_desc = (row.get(col_map.get("description", "")) or "").strip()
        if not raw_desc:
            continue
        if "amount" in col_map:
            signed = _parse_float(row.get(col_map["amount"]))
        else:
            credit = abs(_parse_float(row.get(col_map.get("credit", ""))))
            debit = abs(_parse_float(row.get(col_map.get("debit", ""))))
            signed = credit - debit
        if signed == 0.0:
            continue
        iso_date = _parse_iso_date(row.get(col_map.get("date", "")) or "")
        clean_desc, tx_type, inferred_cat = _classify_hsbc_description(raw_desc, signed)
        csv_cat = (row.get(col_map.get("category", "")) or "").strip()
        curr = (
            row.get(col_map.get("currency", "")) or default_currency
        ).strip().upper()[:3] or default_currency.upper()
        results.append(
            {
                "date": iso_date,
                "month": iso_date[:7],
                "description": clean_desc,
                "raw_description": raw_desc,
                "amount": round(signed, 2),
                "transaction_type": tx_type,
                "category": csv_cat or inferred_cat,
                "currency": curr,
            }
        )
    return results


_TRANSFER_OR_REPAY_RE = re.compile(
    r"(internet transfer|mobile transfer|payment received|thank you|"
    r"direct debit payment|card payment|amex payment|american express|"
    r"trading\s*212|revolut\s*top|pot transfer|flex payment|"
    r"faster payment\s+to\s+self|tfr$)",
    re.IGNORECASE,
)


def _is_likely_transfer(desc: str, category: str = "") -> bool:
    if category.strip().lower() in ("transfer", "transfers", "credit card payment", "savings"):
        return True
    return bool(_TRANSFER_OR_REPAY_RE.search(desc or ""))


def parse_expenses_csv_with_metadata(content: str) -> dict[str, Any]:
    """Auto-detect UK bank/card CSVs (HSBC, Amex UK, Monzo, Revolut, Generic) into expense rows."""
    if not content.strip():
        return {"detected_bank": "Unknown", "rows": []}

    cleaned_content = content.lstrip("\ufeff")
    raw_rows = list(csv.reader(io.StringIO(cleaned_content)))
    if _is_headerless_hsbc_rows(raw_rows):
        stmt = parse_bank_statement_csv(cleaned_content, default_currency="GBP")
        rows = [
            {
                "date": r["date"],
                "month": r["month"],
                "merchant": r["description"],
                "amount": abs(r["amount"]),
                "currency": r["currency"],
                "category": "" if r["category"] == "General" else r["category"],
                "is_likely_transfer": _is_likely_transfer(
                    r["raw_description"], r["category"]
                ),
            }
            for r in stmt
            if r["amount"] < 0
        ]
        return {"detected_bank": "HSBC UK", "rows": rows}

    reader = csv.DictReader(io.StringIO(cleaned_content))
    if not reader.fieldnames:
        return {"detected_bank": "Unknown", "rows": []}

    low_fields = {c.strip().lower(): c for c in reader.fieldnames}
    is_amex = (
        any(k in low_fields for k in ("card member", "account #", "extended details"))
        and "amount" in low_fields
    )
    is_monzo = "transaction id" in low_fields and (
        "money out" in low_fields or "emoji" in low_fields
    )
    is_revolut = (
        "started date" in low_fields
        and "completed date" in low_fields
        and "state" in low_fields
    )

    detected_bank = (
        "Amex UK"
        if is_amex
        else "Monzo"
        if is_monzo
        else "Revolut"
        if is_revolut
        else "Bank / Card CSV"
    )

    col_map: dict[str, str] = {}
    for col in reader.fieldnames:
        low = col.strip().lower()
        if low in ("date", "transaction date", "posted date", "started date", "time"):
            col_map.setdefault("date", col)
        elif low in ("description", "merchant", "name", "payee", "details", "narrative"):
            col_map.setdefault("merchant", col)
        elif low in ("amount", "value", "money out", "debit", "gbp", "total"):
            if "amount" not in col_map or low == "money out":
                col_map["amount"] = col
        elif low in ("category",):
            col_map.setdefault("category", col)
        elif low in ("currency",):
            col_map.setdefault("currency", col)
        elif low in ("state",):
            col_map.setdefault("state", col)

    raw_entries: list[tuple[dict[str, Any], float]] = []
    has_negative = False
    has_positive = False
    for row in reader:
        if is_revolut:
            state = (row.get(col_map.get("state", "")) or "").strip().upper()
            if state and state not in ("COMPLETED", "PENDING"):
                continue
        merchant = (row.get(col_map.get("merchant", "")) or "").strip()
        raw_amount = _parse_float(row.get(col_map.get("amount", "")))
        if not merchant or raw_amount == 0:
            continue
        if raw_amount < 0:
            has_negative = True
        else:
            has_positive = True
        raw_entries.append((row, raw_amount))

    # Amex UK uses POSITIVE for spend and NEGATIVE for repayments/refunds.
    # Most UK bank accounts (HSBC, Monzo, Revolut) use NEGATIVE for spend, POSITIVE for inflows.
    mixed_sign = has_negative and has_positive
    using_money_out_col = col_map.get("amount", "").strip().lower() in ("money out", "debit")

    rows: list[dict[str, Any]] = []
    for row, raw_amount in raw_entries:
        if is_amex:
            if raw_amount < 0:
                continue
        elif mixed_sign and not using_money_out_col and raw_amount > 0:
            continue
        date_str = _parse_iso_date(row.get(col_map.get("date", "")) or "")
        merchant = (row.get(col_map.get("merchant", "")) or "").strip()
        cat = (row.get(col_map.get("category", "")) or "").strip()
        rows.append(
            {
                "date": date_str,
                "month": date_str[:7],
                "merchant": merchant,
                "amount": round(abs(raw_amount), 2),
                "currency": (row.get(col_map.get("currency", "")) or "GBP").strip().upper()[:3]
                or "GBP",
                "category": cat,
                "is_likely_transfer": _is_likely_transfer(merchant, cat),
            }
        )
    return {"detected_bank": detected_bank, "rows": rows}


def parse_bank_expenses_csv(content: str) -> list[dict[str, Any]]:
    """Parse generic bank/card CSV statements (HSBC, Amex UK, Monzo, Revolut) into expense rows."""
    return parse_expenses_csv_with_metadata(content)["rows"]


def parse_broker_csv(content: str) -> list[dict[str, Any]]:
    """Parse Trading 212, Schwab Equity Awards Center (2-row RSU), or generic broker CSVs."""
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
        elif low in ("no. of shares", "quantity", "shares", "release quantity"):
            fmap.setdefault("shares", col)
        elif low in ("net shares", "netsharesdeposited"):
            fmap["net_shares"] = col
        elif low in (
            "price / share",
            "price",
            "fairmarketvalueprice",
            "vestfairmarketvalue",
            "fmv",
        ):
            fmap.setdefault("price", col)
        elif low in ("saleprice",):
            fmap.setdefault("sale_price", col)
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
        elif low in ("awardid",):
            fmap.setdefault("award_id", col)

    # Schwab Equity Awards Center splits each RSU Lapse / Deposit across a parent row
    # (Date, Action, Symbol, Quantity) followed by a child detail row (blank Date/Symbol,
    # carrying AwardId, FairMarketValuePrice / VestFairMarketValue, NetSharesDeposited).
    raw_rows = list(reader)
    merged_rows: list[dict[str, Any]] = []
    for row in raw_rows:
        has_date = bool((row.get(fmap.get("date", "")) or "").strip())
        has_sym = bool((row.get(fmap.get("ticker", "")) or "").strip())
        has_act = bool((row.get(fmap.get("action", "")) or "").strip())
        if not has_date and not has_sym and not has_act and merged_rows:
            parent = merged_rows[-1]
            for k, v in row.items():
                if k and v and str(v).strip() and not str(parent.get(k) or "").strip():
                    parent[k] = v
        else:
            merged_rows.append(dict(row))

    txns: list[dict[str, Any]] = []
    for row in merged_rows:
        action = (row.get(fmap.get("action", "")) or "Market buy").strip()
        low_act = action.lower()
        if "tax withholding" in low_act:
            continue

        ticker = clean_ticker(row.get(fmap.get("ticker", "")) or "")
        gross_shares = abs(_parse_float(row.get(fmap.get("shares", ""))))
        net_shares = abs(_parse_float(row.get(fmap.get("net_shares", ""))))
        shares = net_shares if net_shares > 0 else gross_shares
        total_val = _parse_float(row.get(fmap.get("total", "")))

        # Capture cash deposits & withdrawals ONLY when there is no stock ticker/shares
        # (Trading 212 cash rows have empty Ticker & Shares; Schwab RSU "Deposit" has Ticker+Shares)
        if ("deposit" in low_act or "withdraw" in low_act) and not ticker and shares <= 0:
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

        # Capture stock cash dividends even when shares == 0 (e.g. Schwab Dividend rows)
        if "dividend" in low_act and ticker and shares <= 0 and abs(total_val) > 0:
            exec_date = _parse_iso_date(row.get(fmap.get("date", "")) or "")
            raw_curr = (row.get(fmap.get("currency", "")) or "USD").strip().upper()
            ext_id = (row.get(fmap.get("external_id", "")) or "").strip()
            if not ext_id:
                ext_id = f"div_{exec_date}_{ticker}_{abs(total_val):.2f}"
            txns.append(
                {
                    "external_id": ext_id,
                    "action": action,
                    "ticker": ticker,
                    "name": (row.get(fmap.get("name", "")) or ticker).strip(),
                    "shares": 0.0,
                    "price": 0.0,
                    "currency": raw_curr if raw_curr in ("GBP", "USD", "INR", "EUR") else "USD",
                    "result": 0.0,
                    "total": abs(total_val),
                    "executed_at": exec_date,
                }
            )
            continue

        if not ticker or shares <= 0:
            continue

        price = _parse_float(row.get(fmap.get("price", "")))
        if price <= 0 and "sale_price" in fmap:
            price = _parse_float(row.get(fmap["sale_price"]))

        raw_curr = (row.get(fmap.get("currency", "")) or "USD").strip()
        if raw_curr in ("GBX", "GBp"):
            price = price / 100.0
            raw_curr = "GBP"
        norm_curr = raw_curr.upper()
        exec_date = _parse_iso_date(row.get(fmap.get("date", "")) or "")

        ext_id = (row.get(fmap.get("external_id", "")) or "").strip()
        award_id = (row.get(fmap.get("award_id", "")) or "").strip()
        if not ext_id and award_id:
            ext_id = f"schwab_{exec_date}_{ticker}_{award_id}_{shares:.4f}"

        computed_total = abs(total_val) if abs(total_val) > 0 else round(shares * price, 2)
        # Normalize Schwab RSU "Deposit" / "Lapse" action labels so merge/trades treat them as buys
        norm_action = (
            "RSU Vest"
            if ("lapse" in low_act or ("deposit" in low_act and ticker and shares > 0))
            else action
        )
        raw_name = (row.get(fmap.get("name", "")) or "").strip()
        clean_name = ticker if raw_name.upper() in {"", "RS", "RSU", "CREDIT"} else raw_name
        txns.append(
            {
                "external_id": ext_id,
                "action": norm_action,
                "ticker": ticker,
                "name": clean_name,
                "shares": shares,
                "price": price,
                "currency": norm_curr if norm_curr in ("GBP", "USD", "INR", "EUR") else "USD",
                "result": _parse_float(row.get(fmap.get("result", ""))),
                "total": computed_total,
                "executed_at": exec_date,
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
                if (pos["ticker"].endswith((".NS", ".BO")) or pos["currency"] == "INR")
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
