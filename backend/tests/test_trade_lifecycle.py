"""Tests for delete_trade, move_trade, external_id dedup, and ledger recomputation."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import query_prefix


@pytest.fixture(autouse=True)
def _deterministic_fx(monkeypatch: pytest.MonkeyPatch) -> None:
    fx = {"GBP": 1.0, "USD": 1.25, "INR": 100.0, "EUR": 1.2}
    monkeypatch.setattr("app.modules.portfolio.get_fx_rates", lambda: fx)
    monkeypatch.setattr("app.services.market.get_fx_rates", lambda: fx)


def _mcp_caller(client: TestClient, api_key: str):
    headers = {"X-API-Key": api_key}

    def call_tool(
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
        body = resp.json()["result"]
        if expect_error:
            assert body["isError"] is True, body
            return body["content"][0]["text"]
        assert body["isError"] is False, body
        return json.loads(body["content"][0]["text"])

    return call_tool


def _setup_user_api_key(client: TestClient, headers: dict[str, str] | None = None) -> str:
    resp = client.post(
        "/api/v1/api-keys",
        json={"name": "Trade Lifecycle Test Key"},
        headers=headers or {},
    )
    assert resp.status_code == 200
    return str(resp.json()["api_key"])


def test_delete_mid_history_buy_recomputes_avg_cost_and_realized_pnl(client: TestClient) -> None:
    api_key = _setup_user_api_key(client)
    call_tool = _mcp_caller(client, api_key)

    port = call_tool(1, "create_portfolio", {"name": "US Equities", "broker": "Trading 212"})
    pid = port["id"]

    # Record 3 buys + 1 subsequent sell:
    # Buy 1: 10 @ $100 (2026-01-10)
    # Buy 2: 10 @ $300 (2026-02-10)  <-- will delete this mid-history buy
    # Buy 3: 10 @ $140 (2026-03-10)
    # Pre-sell avg_cost = (1000 + 3000 + 1400) / 30 = $180.00
    # Sell: 10 @ $220 (2026-04-10) -> realized = (220 - 180) * 10 = $400 USD / 1.25 = £320.00 GBP
    bulk = call_tool(
        2,
        "record_trade",
        {
            "portfolio_id": pid,
            "trades": [
                {
                    "action": "buy",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "shares": 10,
                    "price": 100,
                    "currency": "USD",
                    "executed_at": "2026-01-10",
                    "external_id": "BUY_1",
                },
                {
                    "action": "buy",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "shares": 10,
                    "price": 300,
                    "currency": "USD",
                    "executed_at": "2026-02-10",
                    "external_id": "BUY_2",
                },
                {
                    "action": "buy",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "shares": 10,
                    "price": 140,
                    "currency": "USD",
                    "executed_at": "2026-03-10",
                    "external_id": "BUY_3",
                },
                {
                    "action": "sell",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "shares": 10,
                    "price": 220,
                    "currency": "USD",
                    "executed_at": "2026-04-10",
                    "external_id": "SELL_1",
                },
            ],
        },
    )
    assert bulk["count"] == 4
    assert bulk["realized_pnl_gbp"] == 320.0

    # Delete the mid-history buy (BUY_2: 10 @ $300)
    # Remaining buys: 10 @ $100 + 10 @ $140 -> 20 shares @ avg_cost $120.00
    # Sell 10 @ $220 -> realized = (220 - 120) * 10 = $1000 USD / 1.25 = £800.00 GBP
    # Remaining holding: 10 shares @ avg_cost $120.00, cost_basis $1200.00
    del_res = call_tool(
        3,
        "delete_trade",
        {"portfolio_id": pid, "trade_id": "BUY_2"},
    )
    assert del_res["deleted_ids"] == ["BUY_2"]
    assert del_res["not_found_ids"] == []
    assert del_res["realized_pnl_gbp"] == 800.0
    assert del_res["dividends_ytd_gbp"] == 0.0
    assert len(del_res["holdings"]) == 1
    aapl_snap = del_res["holdings"][0]
    assert aapl_snap["ticker"] == "AAPL"
    assert aapl_snap["shares"] == 10.0
    assert aapl_snap["avg_cost"] == 120.0
    assert aapl_snap["cost_basis"] == 1200.0
    assert aapl_snap["status"] == "active"

    # Verify persisted holding & portfolio metadata agree
    detail = client.get(f"/api/v1/portfolios/{pid}", params={"currency": "GBP"}).json()
    assert detail["realized_pnl"] == 800.0
    assert len(detail["holdings"]) == 1
    assert detail["holdings"][0]["shares"] == 10.0
    assert detail["holdings"][0]["avg_cost"] == 120.0


def test_delete_only_buy_removes_holding_and_is_idempotent(client: TestClient) -> None:
    api_key = _setup_user_api_key(client)
    call_tool = _mcp_caller(client, api_key)

    port = call_tool(1, "create_portfolio", {"name": "ISA", "broker": "Trading 212"})
    pid = port["id"]

    # Add a manual-only holding (no TX#) to ensure delete_trade preserves unrelated manual holdings
    manual_h = client.post(
        f"/api/v1/portfolios/{pid}/holdings",
        json={"ticker": "NVDA", "name": "NVIDIA", "shares": 4, "avg_cost": 120, "currency": "USD"},
    )
    assert manual_h.status_code == 200

    rec = call_tool(
        2,
        "record_trade",
        {
            "portfolio_id": pid,
            "action": "buy",
            "ticker": "MSFT",
            "name": "Microsoft",
            "shares": 5,
            "price": 400,
            "currency": "USD",
            "executed_at": "2026-05-01",
            "external_id": "MSFT_ONLY",
        },
    )
    tx_id = rec["transaction"]["id"]
    assert tx_id == "MSFT_ONLY"

    # Batch delete with one valid ID and one non-existent ID
    del_res = call_tool(
        3,
        "delete_trade",
        {"portfolio_id": pid, "trade_ids": ["MSFT_ONLY", "NON_EXISTENT_999"]},
    )
    assert del_res["deleted_ids"] == ["MSFT_ONLY"]
    assert del_res["not_found_ids"] == ["NON_EXISTENT_999"]
    assert del_res["holdings"] == [
        {
            "ticker": "MSFT",
            "shares": 0.0,
            "avg_cost": 0.0,
            "cost_basis": 0.0,
            "status": "deleted",
        }
    ]

    # Holding MSFT must be completely gone from DynamoDB; manual NVDA holding still intact
    detail = client.get(f"/api/v1/portfolios/{pid}").json()
    tickers = [h["ticker"] for h in detail["holdings"]]
    assert "MSFT" not in tickers
    assert "NVDA" in tickers

    # Idempotent retry: deleting the same ID again reports it in not_found_ids without error
    retry = call_tool(
        4,
        "delete_trade",
        {"portfolio_id": pid, "trade_id": "MSFT_ONLY"},
    )
    assert retry["deleted_ids"] == []
    assert retry["not_found_ids"] == ["MSFT_ONLY"]

    # REST single DELETE route also works cleanly and idempotently
    rest_del = client.delete(f"/api/v1/portfolios/{pid}/trades/MSFT_ONLY")
    assert rest_del.status_code == 200
    assert rest_del.json()["not_found_ids"] == ["MSFT_ONLY"]


def test_delete_dividend_decrements_dividends_ytd_gbp(client: TestClient) -> None:
    api_key = _setup_user_api_key(client)
    call_tool = _mcp_caller(client, api_key)

    port = call_tool(1, "create_portfolio", {"name": "Income Fund", "broker": "Trading 212"})
    pid = port["id"]

    # Record a USD dividend ($100 / 1.25 = £80.00) and a GBP dividend (£25.00)
    call_tool(
        2,
        "record_trade",
        {
            "portfolio_id": pid,
            "trades": [
                {
                    "action": "dividend",
                    "ticker": "AAPL",
                    "total": 100.0,
                    "currency": "USD",
                    "executed_at": "2026-06-01",
                    "external_id": "DIV_USD_1",
                },
                {
                    "action": "dividend",
                    "ticker": "VUAG.L",
                    "total": 25.0,
                    "currency": "GBP",
                    "executed_at": "2026-06-15",
                    "external_id": "DIV_GBP_1",
                },
            ],
        },
    )

    # Delete the $100 USD dividend (£80.00) -> remaining dividends_ytd_gbp should be £25.00
    del1 = call_tool(3, "delete_trade", {"portfolio_id": pid, "trade_id": "DIV_USD_1"})
    assert del1["deleted_ids"] == ["DIV_USD_1"]
    assert del1["dividends_ytd_gbp"] == 25.0

    # Delete the £25.00 GBP dividend -> remaining dividends_ytd_gbp should be £0.00
    del2 = call_tool(4, "delete_trade", {"portfolio_id": pid, "trade_id": "DIV_GBP_1"})
    assert del2["deleted_ids"] == ["DIV_GBP_1"]
    assert del2["dividends_ytd_gbp"] == 0.0


def test_move_trade_between_portfolios_recomputes_both_and_preserves_fields(
    client: TestClient,
) -> None:
    api_key = _setup_user_api_key(client)
    call_tool = _mcp_caller(client, api_key)

    src = call_tool(1, "create_portfolio", {"name": "Trading 212 ISA", "broker": "Trading 212"})
    tgt = call_tool(2, "create_portfolio", {"name": "Household Fund", "broker": "Trading 212"})
    src_id = src["id"]
    tgt_id = tgt["id"]

    # Seed source portfolio with VUAG.L, a misplaced AAPL buy, and a misplaced dividend
    call_tool(
        3,
        "record_trade",
        {
            "portfolio_id": src_id,
            "trades": [
                {
                    "action": "buy",
                    "ticker": "VUAG.L",
                    "name": "Vanguard S&P 500",
                    "shares": 10,
                    "price": 80,
                    "currency": "GBP",
                    "executed_at": "2026-01-15",
                    "external_id": "SRC_VUAG_1",
                },
                {
                    "action": "buy",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "shares": 5,
                    "price": 200,
                    "currency": "USD",
                    "executed_at": "2026-02-20",
                    "external_id": "EOF_MOVE_AAPL",
                },
                {
                    "action": "dividend",
                    "ticker": "AAPL",
                    "name": "Apple",
                    "total": 15.0,
                    "currency": "GBP",
                    "executed_at": "2026-03-01",
                    "external_id": "EOF_MOVE_DIV",
                },
            ],
        },
    )

    # Seed target portfolio with an earlier AAPL buy (5 @ $100)
    call_tool(
        4,
        "record_trade",
        {
            "portfolio_id": tgt_id,
            "action": "buy",
            "ticker": "AAPL",
            "name": "Apple",
            "shares": 5,
            "price": 100,
            "currency": "USD",
            "executed_at": "2026-01-05",
            "external_id": "TGT_AAPL_1",
        },
    )

    # Same-portfolio move must be rejected
    err_msg = call_tool(
        5,
        "move_trade",
        {
            "source_portfolio_id": src_id,
            "target_portfolio_id": src_id,
            "trade_ids": ["EOF_MOVE_AAPL"],
        },
        expect_error=True,
    )
    assert "different" in err_msg.lower()

    # Move AAPL buy + AAPL dividend (+ 1 missing ID) from src to tgt
    moved = call_tool(
        6,
        "move_trade",
        {
            "source_portfolio_id": src_id,
            "target_portfolio_id": tgt_id,
            "trade_ids": ["EOF_MOVE_AAPL", "EOF_MOVE_DIV", "DOES_NOT_EXIST"],
        },
    )
    assert moved["moved_ids"] == ["EOF_MOVE_AAPL", "EOF_MOVE_DIV"]
    assert moved["not_found_ids"] == ["DOES_NOT_EXIST"]

    # Source portfolio: AAPL holding deleted, dividends_ytd_gbp = 0, VUAG.L intact
    assert moved["source_portfolio"]["portfolio_id"] == src_id
    assert moved["source_portfolio"]["dividends_ytd_gbp"] == 0.0
    assert moved["source_portfolio"]["holdings"] == [
        {
            "ticker": "AAPL",
            "shares": 0.0,
            "avg_cost": 0.0,
            "cost_basis": 0.0,
            "status": "deleted",
        }
    ]
    src_detail = client.get(f"/api/v1/portfolios/{src_id}").json()
    assert [h["ticker"] for h in src_detail["holdings"]] == ["VUAG.L"]

    # Target portfolio: AAPL merged to 10 shares @ $150 avg_cost ($1500 cost_basis), div = £15
    assert moved["target_portfolio"]["portfolio_id"] == tgt_id
    assert moved["target_portfolio"]["dividends_ytd_gbp"] == 15.0
    assert len(moved["target_portfolio"]["holdings"]) == 1
    tgt_aapl = moved["target_portfolio"]["holdings"][0]
    assert tgt_aapl["ticker"] == "AAPL"
    assert tgt_aapl["shares"] == 10.0
    assert tgt_aapl["avg_cost"] == 150.0
    assert tgt_aapl["cost_basis"] == 1500.0
    assert tgt_aapl["status"] == "active"

    # Verify original transaction fields were preserved under PK = PORT#<target_portfolio_id>
    tgt_txns = query_prefix(f"PORT#{tgt_id}", "TX#")
    moved_tx = next(t for t in tgt_txns if t["id"] == "EOF_MOVE_AAPL")
    assert moved_tx["executed_at"] == "2026-02-20"
    assert moved_tx["action"] == "Market buy"
    assert moved_tx["ticker"] == "AAPL"
    assert moved_tx["shares"] == 5.0
    assert moved_tx["price"] == 200.0
    assert moved_tx["currency"] == "USD"
    assert moved_tx["total"] == 800.0  # 1000 USD / 1.25 GBP
    assert moved_tx["external_id"] == "EOF_MOVE_AAPL"

    # Verify source no longer contains moved TX# records
    src_tx_ids = {t["id"] for t in query_prefix(f"PORT#{src_id}", "TX#")}
    assert "EOF_MOVE_AAPL" not in src_tx_ids
    assert "EOF_MOVE_DIV" not in src_tx_ids
    assert "SRC_VUAG_1" in src_tx_ids


def test_record_trade_external_id_deduplication_single_and_batch(client: TestClient) -> None:
    api_key = _setup_user_api_key(client)
    call_tool = _mcp_caller(client, api_key)

    port = call_tool(1, "create_portfolio", {"name": "Broker Sync", "broker": "Trading 212"})
    pid = port["id"]

    # 1. Single record_trade with broker external_id
    first = call_tool(
        2,
        "record_trade",
        {
            "portfolio_id": pid,
            "action": "buy",
            "ticker": "GOOG",
            "name": "Alphabet",
            "shares": 3,
            "price": 180,
            "currency": "USD",
            "executed_at": "2026-07-01",
            "external_id": "EOF62706275901",
        },
    )
    assert first["transaction"]["id"] == "EOF62706275901"
    assert first["transaction"]["external_id"] == "EOF62706275901"
    assert first["skipped_duplicates"] == []

    # 2. Re-recording same external_id via single record_trade skips duplicate
    dup_single = call_tool(
        3,
        "record_trade",
        {
            "portfolio_id": pid,
            "action": "buy",
            "ticker": "GOOG",
            "name": "Alphabet",
            "shares": 3,
            "price": 180,
            "currency": "USD",
            "executed_at": "2026-07-01",
            "external_id": "EOF62706275901",
        },
    )
    assert dup_single["skipped_duplicates"] == ["EOF62706275901"]
    assert dup_single["duplicate"] is True

    # 3. Batch record_trade skips both existing external_id and intra-batch duplicate
    batch = call_tool(
        4,
        "record_trade",
        {
            "portfolio_id": pid,
            "trades": [
                {
                    "action": "buy",
                    "ticker": "GOOG",
                    "shares": 3,
                    "price": 180,
                    "currency": "USD",
                    "executed_at": "2026-07-01",
                    "external_id": "EOF62706275901",
                },
                {
                    "action": "buy",
                    "ticker": "GOOG",
                    "shares": 2,
                    "price": 205,
                    "currency": "USD",
                    "executed_at": "2026-07-10",
                    "external_id": "EOF62706275902",
                },
                {
                    "action": "buy",
                    "ticker": "GOOG",
                    "shares": 2,
                    "price": 205,
                    "currency": "USD",
                    "executed_at": "2026-07-10",
                    "external_id": "EOF62706275902",
                },
            ],
        },
    )
    assert batch["count"] == 1
    assert batch["skipped_duplicates"] == ["EOF62706275901", "EOF62706275902"]
    assert batch["transactions"][0]["id"] == "EOF62706275902"

    # Verify total GOOG shares = 3 + 2 = 5 (NOT 13!), avg_cost = (540 + 410) / 5 = 190.0
    detail = client.get(f"/api/v1/portfolios/{pid}").json()
    assert len(detail["holdings"]) == 1
    goog = detail["holdings"][0]
    assert goog["shares"] == 5.0
    assert goog["avg_cost"] == 190.0


def test_cross_household_ownership_rejected_for_delete_and_move(client: TestClient) -> None:
    user_a_hdrs = {"x-dev-user-id": "owner-a", "x-dev-user-email": "a@arca.dev"}
    user_b_hdrs = {"x-dev-user-id": "other-b", "x-dev-user-email": "b@arca.dev"}

    key_a = _setup_user_api_key(client, user_a_hdrs)
    key_b = _setup_user_api_key(client, user_b_hdrs)
    call_a = _mcp_caller(client, key_a)
    call_b = _mcp_caller(client, key_b)

    port_a = call_a(1, "create_portfolio", {"name": "Alice ISA", "broker": "T212"})
    port_b = call_b(1, "create_portfolio", {"name": "Bob ISA", "broker": "T212"})
    call_a(
        2,
        "record_trade",
        {
            "portfolio_id": port_a["id"],
            "action": "buy",
            "ticker": "AAPL",
            "shares": 2,
            "price": 150,
            "currency": "USD",
            "external_id": "ALICE_TX_1",
        },
    )

    # Bob cannot delete Alice's trade or move it into Bob's portfolio
    del_err = call_b(
        2,
        "delete_trade",
        {"portfolio_id": port_a["id"], "trade_id": "ALICE_TX_1"},
        expect_error=True,
    )
    assert "not found" in del_err.lower()

    move_err = call_b(
        3,
        "move_trade",
        {
            "source_portfolio_id": port_a["id"],
            "target_portfolio_id": port_b["id"],
            "trade_ids": ["ALICE_TX_1"],
        },
        expect_error=True,
    )
    assert "not found" in move_err.lower()

    # Alice's trade is completely untouched
    alice_txns = query_prefix(f"PORT#{port_a['id']}", "TX#")
    assert len(alice_txns) == 1
    assert alice_txns[0]["id"] == "ALICE_TX_1"
