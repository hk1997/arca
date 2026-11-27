#!/usr/bin/env python3
"""One-time migration from legacy Postgres SQL backup into Arca DynamoDB single table."""

import json
import re
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3

SQL_BACKUP = Path("/Users/hardikkhandelwal/Data/projects/agentic-stock-analyzer/db_backup_2026_08_16.sql")
TABLE_NAME = "arca-prod-table"
REGION = "eu-north-1"
HOUSEHOLD_ID = "hh_hardik_saumya"

HARDIK_SUB = "d0cc09cc-10d1-70cb-6187-ebcc569c8f94"
SAUMYA_SUB = "70cc19fc-20e1-7066-dbbe-42548933af34"

OLD_TO_NEW_USER = {
    "14": {
        "user_id": HARDIK_SUB,
        "email": "khandelwal.hardik14@gmail.com",
        "name": "Hardik Khandelwal",
    },
    "13": {
        "user_id": SAUMYA_SUB,
        "email": "saumyavib2018@gmail.com",
        "name": "Saumya Sinha",
    },
}

FX_FROM_GBP = {"GBP": 1.0, "USD": 1.27, "INR": 107.4, "EUR": 1.19}


def to_ddb(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(round(value, 6)))
    if isinstance(value, dict):
        return {k: to_ddb(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [to_ddb(v) for v in value]
    return value


def parse_sql_copy_tables(path: Path) -> dict[str, list[dict[str, str | None]]]:
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(r"COPY public\.(\w+) \(([^)]+)\) FROM stdin;\n(.*?)\n\\\.", re.DOTALL)
    tables: dict[str, list[dict[str, str | None]]] = {}
    for m in pattern.finditer(text):
        cols = [c.strip().strip('"') for c in m.group(2).split(",")]
        rows = []
        for line in m.group(3).splitlines():
            if not line.strip():
                continue
            vals = line.split("\t")
            rows.append(dict(zip(cols, [None if v == "\\N" else v for v in vals])))
        tables[m.group(1)] = rows
    return tables


def map_account_class(raw: str | None) -> str:
    mapping = {
        "cash": "cash",
        "portfolio": "brokerage",
        "real_estate": "property",
        "pension": "pension",
        "gold": "gold",
        "credit_card": "credit_card",
        "loan": "loan",
    }
    return mapping.get((raw or "cash").lower(), "other")


def main() -> None:
    if not SQL_BACKUP.exists():
        print(f"Backup file not found: {SQL_BACKUP}", file=sys.stderr)
        sys.exit(1)

    tables = parse_sql_copy_tables(SQL_BACKUP)
    ddb = boto3.resource("dynamodb", region_name=REGION)
    table = ddb.Table(TABLE_NAME)
    now = datetime.now(UTC).isoformat()
    today = datetime.now(UTC).strftime("%Y-%m-%d")

    # 1. Clean existing items in table so migration is clean & idempotent
    scan = table.scan(ProjectionExpression="pk, sk")
    with table.batch_writer() as batch:
        for item in scan.get("Items", []):
            batch.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})

    items_to_write: list[dict[str, Any]] = []

    # 2. Users + Linked Household
    members = list(OLD_TO_NEW_USER.values())
    for u in members:
        items_to_write.append(
            {
                "pk": f"USER#{u['user_id']}",
                "sk": "PROFILE",
                "gsi1pk": "USERS",
                "gsi1sk": f"USER#{u['user_id']}",
                "user_id": u["user_id"],
                "email": u["email"],
                "name": u["name"],
                "household_id": HOUSEHOLD_ID,
                "default_currency": "GBP",
                "created_at": now,
            }
        )

    items_to_write.append(
        {
            "pk": f"HH#{HOUSEHOLD_ID}",
            "sk": "META",
            "gsi1pk": "HOUSEHOLDS",
            "gsi1sk": f"HH#{HOUSEHOLD_ID}",
            "household_id": HOUSEHOLD_ID,
            "created_by": HARDIK_SUB,
            "members": members,
            "created_at": now,
        }
    )

    # 3. Portfolios & Holdings (compute cost/value per portfolio first so linked accounts get balances)
    real_portfolios = [p for p in tables.get("portfolios", []) if p["owner_id"] in OLD_TO_NEW_USER]
    port_id_map: dict[str, str] = {}
    account_to_port_value_usd: dict[str, float] = {}
    port_value_gbp: dict[str, float] = {}

    for p in real_portfolios:
        new_pid = f"port_{p['id']}"
        port_id_map[str(p["id"])] = new_pid
        owner_sub = OLD_TO_NEW_USER[str(p["owner_id"])]["user_id"]
        port_holdings = [
            h for h in tables.get("portfolio_holdings", []) if str(h["portfolio_id"]) == str(p["id"])
        ]

        total_usd = 0.0
        for h in port_holdings:
            ticker = str(h["ticker"]).strip().upper()
            shares = float(h["shares"] or 0)
            avg_cost = float(h["avg_cost_basis"] or 0)
            total_usd += shares * avg_cost
            items_to_write.append(
                {
                    "pk": f"PORT#{new_pid}",
                    "sk": f"HOLDING#{ticker}",
                    "id": f"{new_pid}_{ticker}",
                    "portfolio_id": new_pid,
                    "ticker": ticker,
                    "name": ticker,
                    "shares": round(shares, 6),
                    "avg_cost": round(avg_cost, 4),
                    "currency": "USD",
                    "market": "UK" if ticker.endswith(".L") else "IN" if ticker.endswith(".NS") else "US",
                    "sector": "Equity",
                    "updated_at": now,
                }
            )

        if p.get("account_id"):
            account_to_port_value_usd[str(p["account_id"])] = round(total_usd, 2)
        port_value_gbp[str(p["id"])] = round(total_usd / FX_FROM_GBP["USD"], 2)

        broker = (
            "Trading 212"
            if "212" in str(p["name"]) or "ISA" in str(p["name"])
            else "Charles Schwab"
            if "Schwab" in str(p["name"])
            else "Morgan Stanley"
            if "Morgan" in str(p["name"])
            else "Brokerage"
        )
        items_to_write.append(
            {
                "pk": f"HH#{HOUSEHOLD_ID}",
                "sk": f"PORT#{new_pid}",
                "id": new_pid,
                "owner_id": owner_sub,
                "name": str(p["name"]),
                "broker": broker,
                "realized_pnl_gbp": 0.0,
                "created_at": str(p.get("created_at") or now),
                "updated_at": now,
            }
        )

    # 4. Accounts
    real_accounts = [a for a in tables.get("accounts", []) if a["owner_id"] in OLD_TO_NEW_USER]
    acc_id_map: dict[str, str] = {}
    acc_balance_gbp: dict[str, float] = {}
    total_assets_gbp = 0.0
    total_liabilities_gbp = 0.0

    for a in real_accounts:
        old_aid = str(a["id"])
        new_aid = f"acc_{old_aid}"
        acc_id_map[old_aid] = new_aid
        owner_sub = OLD_TO_NEW_USER[str(a["owner_id"])]["user_id"]
        currency = str(a.get("currency") or "GBP").upper()
        if currency not in FX_FROM_GBP:
            currency = "GBP"
        balance = float(a.get("balance") or 0.0)
        acc_class = map_account_class(a.get("account_class"))

        # Populate brokerage account balance from linked portfolio holdings if stored as 0
        if acc_class == "brokerage" and balance == 0.0 and old_aid in account_to_port_value_usd:
            val_usd = account_to_port_value_usd[old_aid]
            balance = round((val_usd / FX_FROM_GBP["USD"]) * FX_FROM_GBP[currency], 2)

        bal_gbp = balance / FX_FROM_GBP[currency]
        acc_balance_gbp[old_aid] = round(bal_gbp, 2)
        classification = "liability" if a.get("classification") == "liability" else "asset"
        if classification == "liability":
            total_liabilities_gbp += bal_gbp
        else:
            total_assets_gbp += bal_gbp

        items_to_write.append(
            {
                "pk": f"HH#{HOUSEHOLD_ID}",
                "sk": f"ACC#{new_aid}",
                "id": new_aid,
                "owner_id": owner_sub,
                "name": str(a["name"]),
                "institution": str(a.get("description") or a["name"]),
                "classification": classification,
                "account_class": acc_class,
                "balance": round(balance, 2),
                "currency": currency,
                "created_at": str(a.get("created_at") or now),
                "updated_at": str(a.get("updated_at") or now),
            }
        )

    # 5. Account Transactions
    tx_count = 0
    for tx in tables.get("account_transactions", []):
        old_aid = str(tx.get("account_id") or "")
        if old_aid not in acc_id_map:
            continue
        new_aid = acc_id_map[old_aid]
        tx_date = str(tx.get("date") or today)[:10]
        tx_id = f"tx_{tx['id']}"
        items_to_write.append(
            {
                "pk": f"ACC#{new_aid}",
                "sk": f"TX#{tx_date}#{tx_id}",
                "id": tx_id,
                "account_id": new_aid,
                "date": tx_date,
                "amount": round(float(tx.get("amount") or 0.0), 2),
                "transaction_type": str(tx.get("transaction_type") or "expense"),
                "category": str(tx.get("category") or "General"),
                "description": str(tx.get("description") or ""),
                "created_at": str(tx.get("created_at") or now),
            }
        )
        tx_count += 1

    # 6. Expenses
    exp_count = 0
    for e in tables.get("expenses", []):
        if e["owner_id"] not in OLD_TO_NEW_USER:
            continue
        owner_sub = OLD_TO_NEW_USER[str(e["owner_id"])]["user_id"]
        exp_date = str(e.get("date") or today)[:10]
        month = exp_date[:7]
        exp_id = f"exp_{e['id']}"
        amount = round(float(e.get("amount") or 0.0), 2)
        category = str(e.get("category") or "Uncategorized").strip()
        is_joint = str(e.get("is_joint") or "0") in ("1", "t", "true", "True")
        items_to_write.append(
            {
                "pk": f"HH#{HOUSEHOLD_ID}",
                "sk": f"EXP#{month}#{exp_date}#{exp_id}",
                "id": exp_id,
                "owner_id": owner_sub,
                "date": exp_date,
                "month": month,
                "merchant": str(e.get("description") or category).strip(),
                "category": category,
                "amount": amount,
                "currency": "GBP",
                "amount_gbp": amount,
                "is_joint": is_joint,
                "uncategorized": category.lower() == "uncategorized",
                "created_at": str(e.get("created_at") or now),
            }
        )
        exp_count += 1

    # 7. Category Rules
    rule_count = 0
    for r in tables.get("expense_category_rules", []):
        if r["owner_id"] not in OLD_TO_NEW_USER:
            continue
        rule_id = f"rule_{r['id']}"
        items_to_write.append(
            {
                "pk": f"HH#{HOUSEHOLD_ID}",
                "sk": f"RULE#{rule_id}",
                "id": rule_id,
                "pattern": str(r["regex_pattern"]),
                "category": str(r["category_name"]),
                "created_at": str(r.get("created_at") or now),
            }
        )
        rule_count += 1

    # 8. Financial Goals
    goal_count = 0
    for g in tables.get("financial_goals", []):
        if g["owner_id"] not in OLD_TO_NEW_USER:
            continue
        owner_sub = OLD_TO_NEW_USER[str(g["owner_id"])]["user_id"]
        goal_id = f"goal_{g['id']}"
        linked_type = str(g.get("linked_asset_type") or "")
        linked_id = str(g.get("linked_asset_id") or "")
        current_gbp = 0.0
        linked_label = "Manual"
        if linked_type == "account" and linked_id in acc_balance_gbp:
            current_gbp = acc_balance_gbp[linked_id]
            linked_acc = next((a for a in real_accounts if str(a["id"]) == linked_id), None)
            linked_label = str(linked_acc["name"]) if linked_acc else "Linked Account"
        elif linked_type == "portfolio" and linked_id in port_value_gbp:
            current_gbp = port_value_gbp[linked_id]
            linked_p = next((p for p in real_portfolios if str(p["id"]) == linked_id), None)
            linked_label = str(linked_p["name"]) if linked_p else "Linked Portfolio"

        monthly_gbp = 0.0
        if g.get("cash_flows"):
            try:
                flows = json.loads(str(g["cash_flows"]))
                monthly_gbp = sum(
                    float(f.get("amount", 0)) for f in flows if f.get("type") == "continuous"
                )
            except Exception:
                pass

        items_to_write.append(
            {
                "pk": f"HH#{HOUSEHOLD_ID}",
                "sk": f"GOAL#{goal_id}",
                "id": goal_id,
                "owner_id": owner_sub,
                "title": str(g["title"]),
                "category": str(g.get("category") or "Savings"),
                "target_gbp": round(float(g["target_amount"]), 2),
                "current_gbp": round(current_gbp, 2),
                "target_date": str(g["target_date"])[:10],
                "linked_label": linked_label,
                "is_shared": True,
                "monthly_contribution_gbp": round(monthly_gbp, 2),
                "created_at": str(g.get("created_at") or now),
                "updated_at": now,
            }
        )
        goal_count += 1

    # 9. Automations & Initial Net Worth Snapshot
    for auto in (
        {
            "id": "nightly_snapshot",
            "name": "Nightly Net Worth Snapshot",
            "schedule": "Daily · 23:59 UTC",
            "description": "Captures accounts & net worth into DynamoDB time-series.",
            "enabled": True,
            "last_run": today,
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
    ):
        items_to_write.append({"pk": f"HH#{HOUSEHOLD_ID}", "sk": f"AUTO#{auto['id']}", **auto})

    items_to_write.append(
        {
            "pk": f"HH#{HOUSEHOLD_ID}",
            "sk": f"SNAP#{today}",
            "date": today,
            "total_assets_gbp": round(total_assets_gbp, 2),
            "total_liabilities_gbp": round(total_liabilities_gbp, 2),
            "net_worth_gbp": round(total_assets_gbp - total_liabilities_gbp, 2),
            "updated_at": now,
        }
    )

    with table.batch_writer(overwrite_by_pkeys=["pk", "sk"]) as batch:
        for item in items_to_write:
            batch.put_item(Item=to_ddb(item))

    print(
        f"Migrated {len(items_to_write)} items to {TABLE_NAME} ({HOUSEHOLD_ID}):\n"
        f"  Users linked: Hardik + Saumya\n"
        f"  Accounts: {len(real_accounts)} (Net Worth ~£{round(total_assets_gbp - total_liabilities_gbp):,})\n"
        f"  Account Txns: {tx_count}\n"
        f"  Expenses: {exp_count}\n"
        f"  Category Rules: {rule_count}\n"
        f"  Portfolios: {len(real_portfolios)} (Holdings: {sum(1 for i in items_to_write if i['sk'].startswith('HOLDING#'))})\n"
        f"  Goals: {goal_count}"
    )


if __name__ == "__main__":
    main()
