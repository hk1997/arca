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
    ExpenseBatchUpdateRequest,
    ExpenseCommitRequest,
    ExpenseCreate,
    ExpenseDeleteRequest,
    ExpenseUpdate,
    utc_now_iso,
)
from app.services.csv_parser import parse_bank_expenses_csv, parse_expenses_csv_with_metadata
from app.services.market import convert_amount, get_fx_rates

router = APIRouter(prefix="/api/v1", tags=["expenses"])


def _clean_money(val: float) -> float:
    r = round(float(val), 2)
    return 0.0 if r == 0.0 else r


def _normalize_expense_ids(
    expense_id: str | None = None,
    expense_ids: list[str] | None = None,
    *,
    max_items: int = 50,
) -> list[str]:
    raw: list[str] = []
    if expense_id is not None and str(expense_id).strip():
        raw.append(str(expense_id).strip())
    if expense_ids is not None:
        for eid in expense_ids:
            cleaned = str(eid).strip()
            if cleaned:
                raw.append(cleaned)
    deduped = list(dict.fromkeys(raw))
    if not deduped:
        raise HTTPException(
            status_code=400,
            detail="Provide expense_id or a non-empty expense_ids array (1-50 IDs)",
        )
    if len(deduped) > max_items:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {max_items} expense IDs per request",
        )
    return deduped


def _apply_expense_patch(
    target: dict[str, Any],
    payload: ExpenseUpdate,
    rates: dict[str, float],
) -> tuple[dict[str, Any], tuple[str, str] | None]:
    dedup_dirty = False
    if payload.merchant is not None:
        target["merchant"] = payload.merchant.strip()
        dedup_dirty = True
    if payload.category is not None:
        target["category"] = payload.category.strip()
        target["uncategorized"] = payload.category.strip().lower() == "uncategorized"

    if payload.amount is not None:
        signed_amt = _clean_money(payload.amount)
        is_refund = signed_amt < 0
        target["amount"] = signed_amt
        target["is_refund"] = is_refund
        target["entry_type"] = "credit" if is_refund else "expense"
        target["amount_gbp"] = _clean_money(
            convert_amount(signed_amt, str(target.get("currency", "GBP")), "GBP", rates)
        )
        dedup_dirty = True
    elif payload.is_refund is not None or payload.entry_type is not None:
        want_refund = (
            bool(payload.is_refund)
            if payload.is_refund is not None
            else payload.entry_type in ("credit", "refund")
        )
        curr_amt = float(target.get("amount", target.get("amount_gbp", 0.0)))
        signed_amt = _clean_money(-abs(curr_amt) if want_refund else abs(curr_amt))
        target["amount"] = signed_amt
        target["is_refund"] = want_refund
        target["entry_type"] = "credit" if want_refund else "expense"
        target["amount_gbp"] = _clean_money(
            convert_amount(signed_amt, str(target.get("currency", "GBP")), "GBP", rates)
        )
        dedup_dirty = True

    if payload.is_joint is not None:
        target["is_joint"] = payload.is_joint
    if payload.uncategorized is not None:
        target["uncategorized"] = payload.uncategorized

    if dedup_dirty:
        target["dedup_key"] = _expense_dedup_key(
            str(target.get("date", "")),
            str(target.get("merchant", "")),
            float(target.get("amount", target.get("amount_gbp", 0.0))),
            str(target.get("currency", "GBP")),
        )

    target["updated_at"] = utc_now_iso()
    saved = put_item(target)

    rule_spec: tuple[str, str] | None = None
    if payload.save_rule and payload.category:
        parts = str(target.get("merchant", "")).split()
        token = re.sub(r"[^A-Z0-9]", "", parts[0].upper()) if parts else ""
        if token:
            rule_spec = (token, payload.category.strip())
    return saved, rule_spec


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
    amount = _clean_money(payload.amount)
    amount_gbp = _clean_money(convert_amount(amount, payload.currency, "GBP", rates))
    is_refund = bool(payload.is_refund or amount < 0)
    entry_type = "credit" if is_refund else "expense"
    merchant = payload.merchant.strip()
    dk = _expense_dedup_key(exp_date, merchant, amount, payload.currency)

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
        "amount": amount,
        "currency": payload.currency,
        "amount_gbp": amount_gbp,
        "is_joint": payload.is_joint,
        "is_refund": is_refund,
        "entry_type": entry_type,
        "uncategorized": payload.category.strip().lower() == "uncategorized",
        "created_at": utc_now_iso(),
    }
    return put_item(item)


@router.post("/expenses/delete")
def delete_expenses(
    payload: ExpenseDeleteRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Delete 1-50 household expenses idempotently in a single call."""
    target_ids = _normalize_expense_ids(payload.expense_id, payload.expense_ids, max_items=50)
    all_expenses = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    by_id = {str(e.get("id")): e for e in all_expenses if e.get("id")}

    deleted_ids: list[str] = []
    not_found_ids: list[str] = []
    for eid in target_ids:
        target = by_id.get(eid)
        if not target:
            not_found_ids.append(eid)
            continue
        delete_item(str(target["pk"]), str(target["sk"]))
        deleted_ids.append(eid)

    resp: dict[str, Any] = {
        "status": "deleted" if deleted_ids else "not_found",
        "deleted_ids": deleted_ids,
        "not_found_ids": not_found_ids,
        "deleted_count": len(deleted_ids),
    }
    if payload.expense_id and not payload.expense_ids:
        resp["id"] = payload.expense_id.strip()
    return resp


@router.patch("/expenses/batch")
def batch_update_expenses(
    payload: ExpenseBatchUpdateRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Update or recategorize 1-50 household expenses in a single call."""
    all_expenses = query_prefix(f"HH#{ctx.household_id}", "EXP#")
    by_id = {str(e.get("id")): e for e in all_expenses if e.get("id")}
    rates = get_fx_rates()

    updated: list[dict[str, Any]] = []
    not_found_ids: list[str] = []
    created_rules: set[tuple[str, str]] = set()

    for patch in payload.items:
        target = by_id.get(patch.expense_id)
        if not target:
            not_found_ids.append(patch.expense_id)
            continue
        saved, rule_spec = _apply_expense_patch(target, patch, rates)
        by_id[patch.expense_id] = saved
        updated.append(saved)
        if rule_spec and rule_spec not in created_rules:
            created_rules.add(rule_spec)
            token, rule_cat = rule_spec
            rule_id = f"rule_{uuid.uuid4().hex[:8]}"
            put_item(
                {
                    "pk": f"HH#{ctx.household_id}",
                    "sk": f"RULE#{rule_id}",
                    "id": rule_id,
                    "pattern": token,
                    "category": rule_cat,
                    "created_at": utc_now_iso(),
                }
            )

    return {
        "updated_count": len(updated),
        "updated": updated,
        "not_found_ids": not_found_ids,
    }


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

    rates = get_fx_rates()
    saved, rule_spec = _apply_expense_patch(target, payload, rates)
    if rule_spec:
        token, rule_cat = rule_spec
        rule_id = f"rule_{uuid.uuid4().hex[:8]}"
        put_item(
            {
                "pk": f"HH#{ctx.household_id}",
                "sk": f"RULE#{rule_id}",
                "id": rule_id,
                "pattern": token,
                "category": rule_cat,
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
    rounded = _clean_money(amount)
    raw = f"{date_str}|{merchant.strip().lower()}|{rounded:.2f}|{currency.upper()}"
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
        row_amt = _clean_money(row["amount"])
        amount_gbp = _clean_money(convert_amount(row_amt, row["currency"], "GBP", rates))
        row_is_refund = row_amt < 0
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
                "amount": row_amt,
                "currency": row["currency"],
                "amount_gbp": amount_gbp,
                "is_joint": is_joint,
                "is_refund": row_is_refund,
                "entry_type": "credit" if row_is_refund else "expense",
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
        amount = _clean_money(row.amount)
        amount_gbp = _clean_money(convert_amount(amount, row.currency, "GBP", rates))
        is_refund = bool(row.is_refund or amount < 0)
        entry_type = "credit" if is_refund else "expense"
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
                "amount": amount,
                "currency": row.currency,
                "amount_gbp": amount_gbp,
                "is_joint": row.is_joint,
                "is_refund": is_refund,
                "entry_type": entry_type,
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
