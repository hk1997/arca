"""Tests for batch expense delete/update, native refund/credit support, and net aggregations."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import get_item, put_item
from app.modules.automations import generate_monthly_digest
from app.modules.expenses import _expense_dedup_key


@pytest.fixture(autouse=True)
def _mock_expense_fx(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.modules.expenses.get_fx_rates",
        lambda: {"GBP": 1.0, "USD": 1.25, "INR": 100.0, "EUR": 1.2},
    )


def _mcp_headers(client: TestClient) -> dict[str, str]:
    key_resp = client.post("/api/v1/api-keys", json={"name": "Batch Refund MCP Test"})
    assert key_resp.status_code == 200
    return {"X-API-Key": key_resp.json()["api_key"]}


def _call_mcp(
    client: TestClient,
    headers: dict[str, str],
    req_id: int,
    name: str,
    arguments: dict[str, Any],
    *,
    expect_error: bool = False,
) -> Any:
    resp = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200
    result = resp.json()["result"]
    if expect_error:
        assert result["isError"] is True
        return result["content"][0]["text"]
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


def test_batch_delete_expenses_rest_idempotent_and_validated(client: TestClient) -> None:
    created_ids = []
    for idx in range(3):
        r = client.post(
            "/api/v1/expenses",
            json={
                "merchant": f"Coffee {idx}",
                "category": "Dining",
                "amount": 5.0 + idx,
                "currency": "GBP",
                "date": "2026-12-05",
                "is_joint": True,
            },
        )
        assert r.status_code == 200
        created_ids.append(r.json()["id"])

    # Single-ID delete via POST /expenses/delete
    single = client.post("/api/v1/expenses/delete", json={"expense_id": created_ids[0]})
    assert single.status_code == 200
    s_body = single.json()
    assert s_body["status"] == "deleted"
    assert s_body["id"] == created_ids[0]
    assert s_body["deleted_ids"] == [created_ids[0]]
    assert s_body["not_found_ids"] == []
    assert s_body["deleted_count"] == 1

    # Batch delete with duplicates in request + a missing ID
    batch = client.post(
        "/api/v1/expenses/delete",
        json={"expense_ids": [created_ids[1], created_ids[1], created_ids[2], "exp_missing"]},
    )
    assert batch.status_code == 200
    b_body = batch.json()
    assert b_body["status"] == "deleted"
    assert b_body["deleted_ids"] == [created_ids[1], created_ids[2]]
    assert b_body["not_found_ids"] == ["exp_missing"]
    assert b_body["deleted_count"] == 2

    # Idempotent retry on already-deleted IDs
    again = client.post("/api/v1/expenses/delete", json={"expense_ids": created_ids})
    assert again.status_code == 200
    assert again.json()["status"] == "not_found"
    assert again.json()["deleted_ids"] == []
    assert again.json()["not_found_ids"] == created_ids
    assert again.json()["deleted_count"] == 0

    # Validation boundaries: empty, >50, or neither
    assert client.post("/api/v1/expenses/delete", json={}).status_code == 422
    assert client.post("/api/v1/expenses/delete", json={"expense_ids": []}).status_code == 422
    assert (
        client.post(
            "/api/v1/expenses/delete",
            json={"expense_ids": [f"exp_{i}" for i in range(51)]},
        ).status_code
        == 422
    )

    # Legacy single DELETE still returns 404 when missing
    assert client.delete(f"/api/v1/expenses/{created_ids[0]}").status_code == 404


def test_batch_update_expenses_rest_and_rule_dedup(client: TestClient) -> None:
    e1 = client.post(
        "/api/v1/expenses",
        json={
            "merchant": "PRET A MANGER 101",
            "category": "Uncategorized",
            "amount": 8.5,
            "date": "2026-12-02",
            "is_joint": False,
        },
    ).json()
    e2 = client.post(
        "/api/v1/expenses",
        json={
            "merchant": "PRET A MANGER 202",
            "category": "Uncategorized",
            "amount": 9.25,
            "date": "2026-12-03",
            "is_joint": False,
        },
    ).json()

    # Batch recategorize + save_rule dedup + missing ID
    resp = client.patch(
        "/api/v1/expenses/batch",
        json={
            "items": [
                {
                    "expense_id": e1["id"],
                    "category": "Dining",
                    "is_joint": True,
                    "save_rule": True,
                },
                {
                    "expense_id": e2["id"],
                    "category": "Dining",
                    "amount": -9.25,
                    "save_rule": True,
                },
                {
                    "expense_id": "exp_nonexistent",
                    "category": "Travel",
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["updated_count"] == 2
    assert body["not_found_ids"] == ["exp_nonexistent"]

    by_id = {row["id"]: row for row in body["updated"]}
    assert by_id[e1["id"]]["category"] == "Dining"
    assert by_id[e1["id"]]["uncategorized"] is False
    assert by_id[e1["id"]]["is_joint"] is True
    assert by_id[e2["id"]]["amount"] == -9.25
    assert by_id[e2["id"]]["amount_gbp"] == -9.25
    assert by_id[e2["id"]]["is_refund"] is True
    assert by_id[e2["id"]]["entry_type"] == "credit"

    # Rule for PRET -> Dining was deduplicated (created once, not twice)
    rules = client.get("/api/v1/category-rules").json()
    pret_rules = [r for r in rules if r["pattern"] == "PRET" and r["category"] == "Dining"]
    assert len(pret_rules) == 1

    # Single PATCH toggling is_refund without re-entering amount flips sign
    flipped = client.patch(f"/api/v1/expenses/{e1['id']}", json={"is_refund": True})
    assert flipped.status_code == 200
    assert flipped.json()["amount"] == -8.5
    assert flipped.json()["amount_gbp"] == -8.5
    assert flipped.json()["is_refund"] is True
    assert flipped.json()["entry_type"] == "credit"

    unflipped = client.patch(f"/api/v1/expenses/{e1['id']}", json={"entry_type": "expense"})
    assert unflipped.status_code == 200
    assert unflipped.json()["amount"] == 8.5
    assert unflipped.json()["is_refund"] is False
    assert unflipped.json()["entry_type"] == "expense"

    # Validation boundaries for batch update
    assert client.patch("/api/v1/expenses/batch", json={"items": []}).status_code == 422
    assert (
        client.patch(
            "/api/v1/expenses/batch",
            json={"items": [{"expense_id": f"e{i}", "category": "Food"} for i in range(51)]},
        ).status_code
        == 422
    )


def test_refund_normalization_validation_and_dedup_key(client: TestClient) -> None:
    # Historical positive dedup key formula must remain 100% unchanged
    legacy_raw = "2026-12-10|zara uk|50.00|GBP"
    legacy_hash = hashlib.sha1(legacy_raw.encode("utf-8")).hexdigest()[:16]
    assert _expense_dedup_key("2026-12-10", "Zara UK", 50.0, "GBP") == legacy_hash
    # Negative refund key must differ from positive purchase key
    refund_hash = _expense_dedup_key("2026-12-10", "Zara UK", -50.0, "GBP")
    assert refund_hash != legacy_hash

    # 1. Negative amount on POST /expenses
    r1 = client.post(
        "/api/v1/expenses",
        json={"merchant": "Zara UK", "category": "Shopping", "amount": -50.0, "date": "2026-12-10"},
    )
    assert r1.status_code == 200
    assert r1.json()["amount"] == -50.0
    assert r1.json()["amount_gbp"] == -50.0
    assert r1.json()["is_refund"] is True
    assert r1.json()["entry_type"] == "credit"

    # 2. Positive amount + is_refund=True with FX (USD -> GBP @ 1.25)
    r2 = client.post(
        "/api/v1/expenses",
        json={
            "merchant": "Delta Airlines",
            "category": "Travel",
            "amount": 125.0,
            "currency": "USD",
            "is_refund": True,
            "date": "2026-12-11",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["amount"] == -125.0
    assert r2.json()["amount_gbp"] == -100.0
    assert r2.json()["is_refund"] is True
    assert r2.json()["entry_type"] == "credit"

    # 3. Positive amount + entry_type="refund"
    r3 = client.post(
        "/api/v1/expenses",
        json={
            "merchant": "Amazon UK",
            "category": "Shopping",
            "amount": 19.99,
            "entry_type": "refund",
            "date": "2026-12-12",
        },
    )
    assert r3.status_code == 200
    assert r3.json()["amount"] == -19.99
    assert r3.json()["is_refund"] is True
    assert r3.json()["entry_type"] == "credit"

    # 4. Reject zero and contradictory flags
    assert (
        client.post(
            "/api/v1/expenses", json={"merchant": "Zero", "amount": 0}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/expenses",
            json={"merchant": "Bad1", "amount": -10.0, "entry_type": "expense"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/expenses",
            json={"merchant": "Bad2", "amount": 10.0, "is_refund": True, "entry_type": "expense"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/expenses/{r1.json()['id']}",
            json={"is_refund": False, "entry_type": "credit"},
        ).status_code
        == 422
    )

    # 5. Same-day purchase (+50) and refund (-50) persist cleanly via commit; duplicate refund skips
    commit = client.post(
        "/api/v1/expenses/commit",
        json={
            "items": [
                {
                    "date": "2026-12-10",
                    "merchant": "Zara UK",
                    "amount": 50.0,
                    "category": "Shopping",
                },
                {
                    "date": "2026-12-10",
                    "merchant": "Zara UK",
                    "amount": 50.0,
                    "is_refund": True,
                    "category": "Shopping",
                },
            ]
        },
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 1  # +50 imported; -50 already existed from r1
    assert commit.json()["skipped_duplicates"] == 1


def test_remote_mcp_batch_and_refund_aggregations(client: TestClient) -> None:
    headers = _mcp_headers(client)

    # Bulk log mixed charges + refunds
    bulk = _call_mcp(
        client,
        headers,
        1,
        "log_expenses_bulk",
        {
            "items": [
                {
                    "merchant": "John Lewis",
                    "amount": 200.0,
                    "date": "2026-12-04",
                    "category": "Shopping",
                    "is_joint": True,
                },
                {
                    "merchant": "John Lewis",
                    "amount": -60.0,
                    "date": "2026-12-04",
                    "category": "Shopping",
                    "is_joint": True,
                },
                {
                    "merchant": "Waitrose",
                    "amount": 80.0,
                    "date": "2026-12-05",
                    "category": "Groceries",
                    "is_joint": True,
                },
                {
                    "merchant": "Gym Refund",
                    "amount": 20.0,
                    "date": "2026-12-06",
                    "category": "Health",
                    "is_joint": False,
                    "entry_type": "credit",
                },
            ]
        },
    )
    assert bulk["imported"] == 4
    assert bulk["skipped_duplicates"] == 0

    # Verify list_expenses net, gross, refunds, joint, and per-category breakdown
    listed = _call_mcp(client, headers, 2, "list_expenses", {"month": "2026-12"})
    assert listed["count"] == 4
    assert listed["gross_spend_gbp"] == 280.0
    assert listed["refunds_gbp"] == 80.0
    assert listed["total_gbp"] == 200.0
    assert listed["joint_gbp"] == 220.0
    assert listed["by_category_gbp"]["Shopping"] == 140.0
    assert listed["by_category_gbp"]["Groceries"] == 80.0
    assert listed["by_category_gbp"]["Health"] == -20.0

    # Verify get_daily_snapshot includes net, gross, refunds, joint, individual
    snap = _call_mcp(client, headers, 3, "get_daily_snapshot", {"month": "2026-12"})
    ms = snap["month_spend"]
    assert ms["total_gbp"] == 200.0
    assert ms["gross_spend_gbp"] == 280.0
    assert ms["refunds_gbp"] == 80.0
    assert ms["joint_gbp"] == 220.0
    assert ms["individual_gbp"] == -20.0

    # Verify monthly digest subtracts refunds
    me = client.get("/api/v1/me").json()
    digest = generate_monthly_digest(me["household_id"])
    assert digest["spend_gbp"] == 200.0
    assert digest["joint_spend_gbp"] == 220.0

    # MCP batch update_expense
    ids = [row["id"] for row in listed["items"]]
    batch_upd = _call_mcp(
        client,
        headers,
        4,
        "update_expense",
        {
            "items": [
                {"expense_id": ids[0], "category": "Home"},
                {"expense_id": ids[1], "category": "Home"},
                {"expense_id": "exp_ghost", "category": "Home"},
            ]
        },
    )
    assert batch_upd["updated_count"] == 2
    assert batch_upd["not_found_ids"] == ["exp_ghost"]

    # MCP batch delete_expense (idempotent)
    batch_del = _call_mcp(
        client,
        headers,
        5,
        "delete_expense",
        {"expense_ids": [ids[0], ids[1], "exp_ghost"]},
    )
    assert batch_del["status"] == "deleted"
    assert batch_del["deleted_count"] == 2
    assert set(batch_del["deleted_ids"]) == {ids[0], ids[1]}
    assert batch_del["not_found_ids"] == ["exp_ghost"]

    # MCP validation error on empty expense_ids
    err_msg = _call_mcp(
        client,
        headers,
        6,
        "delete_expense",
        {"expense_ids": []},
        expect_error=True,
    )
    assert "expense_ids" in err_msg


def test_cross_household_isolation_for_batch_delete_and_update(client: TestClient) -> None:
    # Seed an expense in a different household directly in DynamoDB
    foreign_pk = "HH#other_household_999"
    foreign_sk = "EXP#2026-12#2026-12-01#exp_foreign01"
    put_item(
        {
            "pk": foreign_pk,
            "sk": foreign_sk,
            "id": "exp_foreign01",
            "owner_id": "other-user",
            "date": "2026-12-01",
            "month": "2026-12",
            "merchant": "Secret Merchant",
            "category": "Shopping",
            "amount": 99.0,
            "currency": "GBP",
            "amount_gbp": 99.0,
            "is_joint": False,
            "is_refund": False,
            "entry_type": "expense",
            "uncategorized": False,
        }
    )

    # Current household attempts batch update and batch delete on foreign ID
    upd = client.patch(
        "/api/v1/expenses/batch",
        json={"items": [{"expense_id": "exp_foreign01", "category": "Hacked"}]},
    )
    assert upd.status_code == 200
    assert upd.json()["updated_count"] == 0
    assert upd.json()["not_found_ids"] == ["exp_foreign01"]

    dl = client.post("/api/v1/expenses/delete", json={"expense_ids": ["exp_foreign01"]})
    assert dl.status_code == 200
    assert dl.json()["deleted_count"] == 0
    assert dl.json()["not_found_ids"] == ["exp_foreign01"]

    # Foreign household's expense must remain untouched
    persisted = get_item(foreign_pk, foreign_sk)
    assert persisted is not None
    assert persisted["category"] == "Shopping"
    assert persisted["merchant"] == "Secret Merchant"
