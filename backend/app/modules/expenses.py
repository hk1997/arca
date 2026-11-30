import hashlib
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    BudgetUpsert,
    CategoryRuleCreate,
    ExpenseCommitRequest,
    ExpenseCreate,
    ExpenseUpdate,
    utc_now_iso,
)
from app.services.csv_parser import parse_bank_expenses_csv, parse_expenses_csv_with_metadata
from app.services.market import convert_amount, get_fx_rates

router = APIRouter(prefix="/api/v1", tags=["expenses"])


def _match_rule(merchant: str, rules: list[dict[str, Any]]) -> str | None:
    for rule in rules:
        pattern = str(rule.get("pattern", ""))
        if not pattern:
            continue
        try:
            if re.search(pattern, merchant, re.IGNORECASE):
                return str(rule["category"])
        except re.error:
            continue
    return None


@router.get("/expenses")
def list_expenses(
    month: str | None = None,
    scope: str = "household",
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    prefix = f"EXP#{month}" if month else "EXP#"
    items = query_prefix(f"HH#{ctx.household_id}", prefix, scan_index_forward=False)
    if scope == "solo":
        items = [i for i in items if i.get("owner_id") == ctx.user_id]
    return items


@router.post("/expenses")
def create_expense(
    payload: ExpenseCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    exp_id = f"exp_{uuid.uuid4().hex[:10]}"
    exp_date = payload.date or datetime.now(UTC).strftime("%Y-%m-%d")
    month = exp_date[:7]
    rates = get_fx_rates()
    amount_gbp = convert_amount(payload.amount, payload.currency, "GBP", rates)
    merchant = payload.merchant.strip()
    dk = _expense_dedup_key(exp_date, merchant, payload.amount, payload.currency)

    item = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"EXP#{month}#{exp_date}#{exp_id}",
        "id": exp_id,
        "dedup_key": dk,
        "owner_id": ctx.user_id,
        "date": exp_date,
        "month": month,
        "merchant": merchant,
        "category": payload.category.strip(),
        "amount": payload.amount,
        "currency": payload.currency,
        "amount_gbp": round(amount_gbp, 2),
        "is_joint": payload.is_joint,
        "uncategorized": payload.category.strip().lower() == "uncategorized",
        "created_at": utc_now_iso(),
    }
    return put_item(item)


@router.patch("/expenses/{expense_id}")
def update_expense(
    expense_id: str,
    payload: ExpenseUpdate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    all_expenses = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    target = next((e for e in all_expenses if e.get("id") == expense_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Expense not found")

    if payload.merchant is not None:
        target["merchant"] = payload.merchant.strip()
    if payload.category is not None:
        target["category"] = payload.category.strip()
        target["uncategorized"] = payload.category.strip().lower() == "uncategorized"
    if payload.amount is not None:
        target["amount"] = payload.amount
        target["amount_gbp"] = round(
            convert_amount(payload.amount, str(target.get("currency", "GBP")), "GBP"), 2
        )
    if payload.is_joint is not None:
        target["is_joint"] = payload.is_joint
    if payload.uncategorized is not None:
        target["uncategorized"] = payload.uncategorized

    target["updated_at"] = utc_now_iso()
    saved = put_item(target)

    if payload.save_rule and payload.category:
        token = re.sub(r"[^A-Z0-9]", "", str(target["merchant"]).split()[0].upper())
        if token:
            rule_id = f"rule_{uuid.uuid4().hex[:8]}"
            put_item(
                {
                    "pk": f"HH#{ctx.household_id}",
                    "sk": f"RULE#{rule_id}",
                    "id": rule_id,
                    "pattern": token,
                    "category": payload.category.strip(),
                    "created_at": utc_now_iso(),
                }
            )
    return saved


@router.delete("/expenses/{expense_id}")
def delete_expense(
    expense_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    all_expenses = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    target = next((e for e in all_expenses if e.get("id") == expense_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Expense not found")
    delete_item(str(target["pk"]), str(target["sk"]))
    return {"status": "deleted", "id": expense_id}


def _expense_dedup_key(date_str: str, merchant: str, amount: float, currency: str) -> str:
    raw = f"{date_str}|{merchant.strip().lower()}|{round(abs(amount), 2):.2f}|{currency.upper()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


@router.post("/expenses/upload")
async def upload_expenses_csv(
    file: UploadFile = File(...),
    is_joint: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    rows = parse_bank_expenses_csv(raw_bytes.decode("utf-8", errors="ignore"))
    rules = query_prefix(f"HH#{ctx.household_id}", "RULE#")
    rates = get_fx_rates()

    existing = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    seen_keys: set[str] = set()
    for e in existing:
        dk = str(e.get("dedup_key") or "")
        if dk:
            seen_keys.add(dk)
        else:
            seen_keys.add(
                _expense_dedup_key(
                    str(e.get("date", "")),
                    str(e.get("merchant", "")),
                    float(e.get("amount", e.get("amount_gbp", 0.0))),
                    str(e.get("currency", "GBP")),
                )
            )

    imported = 0
    skipped_duplicates = 0
    uncategorized_count = 0
    for row in rows:
        dk = _expense_dedup_key(row["date"], row["merchant"], row["amount"], row["currency"])
        if dk in seen_keys:
            skipped_duplicates += 1
            continue
        seen_keys.add(dk)

        matched = row["category"] or _match_rule(row["merchant"], rules) or "Uncategorized"
        is_uncat = matched.lower() == "uncategorized"
        if is_uncat:
            uncategorized_count += 1
        exp_id = f"exp_{uuid.uuid4().hex[:10]}"
        amount_gbp = convert_amount(row["amount"], row["currency"], "GBP", rates)
        put_item(
            {
                "pk": f"HH#{ctx.household_id}",
                "sk": f"EXP#{row['month']}#{row['date']}#{exp_id}",
                "id": exp_id,
                "dedup_key": dk,
                "owner_id": ctx.user_id,
                "date": row["date"],
                "month": row["month"],
                "merchant": row["merchant"],
                "category": matched,
                "amount": row["amount"],
                "currency": row["currency"],
                "amount_gbp": round(amount_gbp, 2),
                "is_joint": is_joint,
                "uncategorized": is_uncat,
                "created_at": utc_now_iso(),
            }
        )
        imported += 1

    return {
        "imported": imported,
        "uncategorized": uncategorized_count,
        "skipped_duplicates": skipped_duplicates,
    }


@router.post("/expenses/preview")
async def preview_expenses_csv(
    file: UploadFile = File(...),
    is_joint: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Parse & classify a bank/card CSV for interactive user review before committing."""
    raw_bytes = await file.read()
    parsed = parse_expenses_csv_with_metadata(raw_bytes.decode("utf-8", errors="ignore"))
    rules = query_prefix(f"HH#{ctx.household_id}", "RULE#")
    rates = get_fx_rates()

    existing = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    seen_keys: set[str] = set()
    for e in existing:
        dk = str(e.get("dedup_key") or "")
        if dk:
            seen_keys.add(dk)
        else:
            seen_keys.add(
                _expense_dedup_key(
                    str(e.get("date", "")),
                    str(e.get("merchant", "")),
                    float(e.get("amount", e.get("amount_gbp", 0.0))),
                    str(e.get("currency", "GBP")),
                )
            )

    preview_rows: list[dict[str, Any]] = []
    batch_keys: set[str] = set()
    dup_count = 0
    transfer_count = 0
    for idx, row in enumerate(parsed["rows"]):
        dk = _expense_dedup_key(row["date"], row["merchant"], row["amount"], row["currency"])
        is_dup = dk in seen_keys or dk in batch_keys
        batch_keys.add(dk)
        if is_dup:
            dup_count += 1
        is_tfr = bool(row.get("is_likely_transfer"))
        if is_tfr:
            transfer_count += 1
        matched = _match_rule(row["merchant"], rules) or row["category"] or "Uncategorized"
        amt_gbp = round(convert_amount(row["amount"], row["currency"], "GBP", rates), 2)
        preview_rows.append(
            {
                "row_id": f"r_{idx}_{dk[:6]}",
                "date": row["date"],
                "month": row["month"],
                "merchant": row["merchant"],
                "amount": row["amount"],
                "amount_gbp": amt_gbp,
                "currency": row["currency"],
                "category": matched,
                "uncategorized": matched.lower() == "uncategorized",
                "is_joint": is_joint,
                "is_duplicate": is_dup,
                "is_likely_transfer": is_tfr,
                "selected": not is_dup and not is_tfr,
            }
        )

    return {
        "detected_bank": parsed["detected_bank"],
        "total_rows": len(preview_rows),
        "duplicates_count": dup_count,
        "transfers_count": transfer_count,
        "rows": preview_rows,
    }


@router.post("/expenses/commit")
def commit_previewed_expenses(
    payload: ExpenseCommitRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Persist user-selected rows from CSV import preview with deterministic dedup."""
    rates = get_fx_rates()
    rules = query_prefix(f"HH#{ctx.household_id}", "RULE#")
    existing = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    seen_keys: set[str] = set()
    for e in existing:
        dk = str(e.get("dedup_key") or "")
        if dk:
            seen_keys.add(dk)
        else:
            seen_keys.add(
                _expense_dedup_key(
                    str(e.get("date", "")),
                    str(e.get("merchant", "")),
                    float(e.get("amount", e.get("amount_gbp", 0.0))),
                    str(e.get("currency", "GBP")),
                )
            )
    imported = 0
    skipped_duplicates = 0
    uncategorized_count = 0
    now = utc_now_iso()

    for row in payload.items:
        dk = _expense_dedup_key(row.date, row.merchant, row.amount, row.currency)
        if dk in seen_keys:
            skipped_duplicates += 1
            continue
        seen_keys.add(dk)
        raw_cat = row.category.strip()
        if not raw_cat or raw_cat.lower() == "uncategorized":
            cat = _match_rule(row.merchant, rules) or "Uncategorized"
        else:
            cat = raw_cat
        is_uncat = cat.lower() == "uncategorized"
        if is_uncat:
            uncategorized_count += 1
        exp_id = f"exp_{uuid.uuid4().hex[:10]}"
        month = row.date[:7]
        amount_gbp = round(convert_amount(row.amount, row.currency, "GBP", rates), 2)
        put_item(
            {
                "pk": f"HH#{ctx.household_id}",
                "sk": f"EXP#{month}#{row.date}#{exp_id}",
                "id": exp_id,
                "dedup_key": dk,
                "owner_id": ctx.user_id,
                "date": row.date,
                "month": month,
                "merchant": row.merchant.strip(),
                "category": cat,
                "amount": round(row.amount, 2),
                "currency": row.currency,
                "amount_gbp": amount_gbp,
                "is_joint": row.is_joint,
                "uncategorized": is_uncat,
                "created_at": now,
            }
        )
        imported += 1

    return {
        "imported": imported,
        "uncategorized": uncategorized_count,
        "skipped_duplicates": skipped_duplicates,
    }


@router.get("/budgets")
def get_budget(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
    item = get_item(f"HH#{ctx.household_id}", "BUDGET#MONTHLY")
    if not item:
        return {"monthly_limit_gbp": 0.0, "category_limits_gbp": {}}
    return {
        "monthly_limit_gbp": float(item.get("monthly_limit_gbp", 0.0)),
        "category_limits_gbp": dict(item.get("category_limits_gbp") or {}),
        "updated_at": item.get("updated_at"),
    }


@router.put("/budgets")
def upsert_budget(
    payload: BudgetUpsert,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    rates = get_fx_rates()
    monthly_gbp = round(convert_amount(payload.monthly_limit, payload.currency, "GBP", rates), 2)
    cat_gbp = {
        k.strip(): round(convert_amount(v, payload.currency, "GBP", rates), 2)
        for k, v in payload.category_limits.items()
        if k.strip() and v > 0
    }
    saved = put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": "BUDGET#MONTHLY",
            "monthly_limit_gbp": monthly_gbp,
            "category_limits_gbp": cat_gbp,
            "updated_at": utc_now_iso(),
        }
    )
    return {
        "monthly_limit_gbp": saved["monthly_limit_gbp"],
        "category_limits_gbp": saved["category_limits_gbp"],
        "updated_at": saved["updated_at"],
    }


@router.get("/category-rules")
def list_category_rules(ctx: AuthContext = Depends(get_auth_context)) -> list[dict[str, Any]]:
    return query_prefix(f"HH#{ctx.household_id}", "RULE#")


@router.post("/category-rules")
def create_category_rule(
    payload: CategoryRuleCreate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    try:
        re.compile(payload.pattern)
    except re.error as exc:
        raise HTTPException(status_code=400, detail=f"Invalid regex pattern: {exc}") from exc

    rule_id = f"rule_{uuid.uuid4().hex[:8]}"
    item = put_item(
        {
            "pk": f"HH#{ctx.household_id}",
            "sk": f"RULE#{rule_id}",
            "id": rule_id,
            "pattern": payload.pattern.strip(),
            "category": payload.category.strip(),
            "created_at": utc_now_iso(),
        }
    )

    # Retro-apply rule to uncategorized expenses
    recategorized = 0
    for exp in query_prefix(f"HH#{ctx.household_id}", "EXP#"):
        if exp.get("uncategorized") and re.search(
            payload.pattern, str(exp.get("merchant", "")), re.IGNORECASE
        ):
            exp["category"] = payload.category.strip()
            exp["uncategorized"] = False
            exp["updated_at"] = utc_now_iso()
            put_item(exp)
            recategorized += 1

    return {**item, "recategorized": recategorized}


@router.delete("/category-rules/{rule_id}")
def remove_category_rule(
    rule_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    existing = get_item(f"HH#{ctx.household_id}", f"RULE#{rule_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Rule not found")
    delete_item(f"HH#{ctx.household_id}", f"RULE#{rule_id}")
    return {"status": "deleted", "id": rule_id}
