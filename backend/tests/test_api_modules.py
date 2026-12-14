from fastapi.testclient import TestClient


def test_household_invite_and_partner_join(client: TestClient) -> None:
    user_a = {"x-dev-user-id": "user-a", "x-dev-user-email": "alice@arca.dev"}
    user_b = {"x-dev-user-id": "user-b", "x-dev-user-email": "bob@arca.dev"}

    me_a = client.get("/api/v1/me", headers=user_a).json()
    invite = client.post("/api/v1/household/invite", headers=user_a).json()
    assert len(invite["invite_code"]) == 8

    joined = client.post(
        "/api/v1/household/join",
        json={"invite_code": invite["invite_code"]},
        headers=user_b,
    )
    assert joined.status_code == 200
    assert joined.json()["household_id"] == me_a["household_id"]
    assert len(joined.json()["members"]) == 2

    # Personal API Key creation, /api/key/v1/* authentication, and revocation
    created_key = client.post(
        "/api/v1/api-keys",
        json={"name": "Gemini CLI"},
        headers=user_a,
    )
    assert created_key.status_code == 200
    raw_key = created_key.json()["api_key"]
    key_id = created_key.json()["id"]
    assert raw_key.startswith("arca_")

    # Valid key succeeds on /api/key/v1/me
    me_via_key = client.get("/api/key/v1/me", headers={"x-api-key": raw_key})
    assert me_via_key.status_code == 200
    assert me_via_key.json()["user_id"] == "user-a"

    # Missing or bogus key is rejected with 401 on /api/key/v1/*
    assert client.get("/api/key/v1/me").status_code == 401
    assert client.get("/api/key/v1/me", headers={"x-api-key": "arca_bogus"}).status_code == 401

    # Revoking key immediately blocks access
    assert client.delete(f"/api/v1/api-keys/{key_id}", headers=user_a).status_code == 200
    assert client.get("/api/key/v1/me", headers={"x-api-key": raw_key}).status_code == 401


def test_accounts_transfer_and_net_worth_snapshot(client: TestClient) -> None:
    acc1 = client.post(
        "/api/v1/accounts",
        json={"name": "Monzo", "balance": 2000, "currency": "GBP", "account_class": "cash"},
    ).json()
    acc2 = client.post(
        "/api/v1/accounts",
        json={"name": "Savings", "balance": 5000, "currency": "GBP", "account_class": "cash"},
    ).json()
    card = client.post(
        "/api/v1/accounts",
        json={
            "name": "Amex",
            "balance": 500,
            "currency": "GBP",
            "classification": "liability",
            "account_class": "credit_card",
        },
    ).json()
    assert card["classification"] == "liability"

    tx = client.post(
        "/api/v1/accounts/transfer",
        json={
            "from_account_id": acc1["id"],
            "to_account_id": acc2["id"],
            "amount": 500,
            "currency": "GBP",
            "note": "Monthly save",
        },
    )
    assert tx.status_code == 200
    assert tx.json()["from_account"]["balance"] == 1500
    assert tx.json()["to_account"]["balance"] == 5500

    history = client.get("/api/v1/net-worth/history").json()
    assert len(history) >= 1
    assert history[-1]["net_worth_gbp"] == 6500.0

    # HSBC UK headerless 3-column CSV import (Bonus Saver / Savings format)
    hsbc_csv = (
        '26/11/2026,401664 71794124 INTERNET TRANSFER TFR,"-2,000.00"\n'
        '01/11/2026,GROSS INTEREST TO 31OCT2026 INT,24.69\n'
        '15/10/2026,401664 71794124 INTERNET TRANSFER TFR,"5,000.00"\n'
        '01/10/2026,ADDED GROSS INT INT,46.11\n'
    )
    stmt = client.post(
        f"/api/v1/accounts/{acc2['id']}/import/csv",
        files={"file": ("TransactionHistory.csv", hsbc_csv.encode("utf-8"), "text/csv")},
    )
    assert stmt.status_code == 200
    sdata = stmt.json()
    assert sdata["imported"] == 4
    assert sdata["skipped_duplicates"] == 0
    assert sdata["interest_earned"] == 70.8
    assert sdata["total_in"] == 5070.8
    assert sdata["total_out"] == 2000.0

    # Re-uploading identical HSBC statement deduplicates 100%
    stmt_dup = client.post(
        f"/api/v1/accounts/{acc2['id']}/import/csv",
        files={"file": ("TransactionHistory.csv", hsbc_csv.encode("utf-8"), "text/csv")},
    )
    assert stmt_dup.status_code == 200
    assert stmt_dup.json()["imported"] == 0
    assert stmt_dup.json()["skipped_duplicates"] == 4

    txns = client.get(f"/api/v1/accounts/{acc2['id']}/transactions").json()
    assert any(t["category"] == "Interest" and t["amount"] == 24.69 for t in txns)
    assert any(t["transaction_type"] == "transfer_out" and t["amount"] == -2000.0 for t in txns)

    # Physical Gold (22K & 24K) live spot pricing
    c_resp = client.get("/api/v1/commodities/prices")
    assert c_resp.status_code == 200
    c_prices = c_resp.json()["prices"]
    assert c_prices["gold_24k"]["per_gram_gbp"] > c_prices["gold_22k"]["per_gram_gbp"] > 0

    gold_acc = client.post(
        "/api/v1/accounts",
        json={
            "name": "22K Gold Jewellery",
            "institution": "Vault",
            "classification": "asset",
            "account_class": "gold",
            "currency": "GBP",
            "commodity_type": "gold_22k",
            "weight_grams": 50.0,
            "cost_basis": 3000.0,
        },
    )
    assert gold_acc.status_code == 200
    gdata = gold_acc.json()
    assert gdata["commodity_type"] == "gold_22k"
    assert gdata["weight_grams"] == 50.0
    assert gdata["balance"] > 0
    assert gdata["live_unit_price"] > 0


def test_expenses_csv_upload_and_regex_rules(client: TestClient) -> None:
    rule = client.post(
        "/api/v1/category-rules",
        json={"pattern": "WAITROSE|SAINSBURY", "category": "Groceries"},
    )
    assert rule.status_code == 200

    csv_body = (
        "Date,Description,Amount,Currency\n"
        "2026-11-26,WAITROSE CANARY WHARF,-64.50,GBP\n"
        "2026-11-27,AMZN MKTP UK,-29.99,GBP\n"
        "2026-11-27,AMZN REFUND,15.00,GBP\n"
    )
    upload = client.post(
        "/api/v1/expenses/upload",
        files={"file": ("bank.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert upload.status_code == 200
    assert upload.json() == {"imported": 2, "uncategorized": 1, "skipped_duplicates": 0}

    # Re-uploading identical bank CSV must deduplicate cleanly
    reupload = client.post(
        "/api/v1/expenses/upload",
        files={"file": ("bank.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert reupload.status_code == 200
    assert reupload.json() == {"imported": 0, "uncategorized": 0, "skipped_duplicates": 2}

    budget_resp = client.put(
        "/api/v1/budgets",
        json={"monthly_limit": 2500, "currency": "GBP", "category_limits": {"Groceries": 500}},
    )
    assert budget_resp.status_code == 200
    assert budget_resp.json()["monthly_limit_gbp"] == 2500.0
    assert client.get("/api/v1/budgets").json()["category_limits_gbp"]["Groceries"] == 500.0

    # Amex UK CSV preview (positive = spend, negative = payment/refund, auto-unchecks transfers)
    amex_csv = (
        "Date,Description,Card Member,Account #,Amount\n"
        "26/11/2026,DISHOOM SHOREDITCH,HARDIK,XXXX-1234,68.50\n"
        "25/11/2026,PAYMENT RECEIVED - THANK YOU,HARDIK,XXXX-1234,-500.00\n"
        "24/11/2026,TRADING 212 TOPUP,HARDIK,XXXX-1234,200.00\n"
    )
    prev = client.post(
        "/api/v1/expenses/preview",
        files={"file": ("amex.csv", amex_csv.encode("utf-8"), "text/csv")},
    )
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["detected_bank"] == "Amex UK"
    assert pdata["total_rows"] == 2  # skipped -500 repayment
    dishoom = next(r for r in pdata["rows"] if "DISHOOM" in r["merchant"])
    t212 = next(r for r in pdata["rows"] if "TRADING 212" in r["merchant"])
    assert dishoom["selected"] is True
    assert t212["is_likely_transfer"] is True
    assert t212["selected"] is False

    commit = client.post(
        "/api/v1/expenses/commit",
        json={
            "items": [
                {
                    "date": dishoom["date"],
                    "merchant": dishoom["merchant"],
                    "amount": dishoom["amount"],
                    "currency": "GBP",
                    "category": "Outing",
                    "is_joint": True,
                }
            ]
        },
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 1

    expenses = client.get("/api/v1/expenses", params={"month": "2026-11"}).json()
    assert len(expenses) == 3
    by_merchant = {e["merchant"]: e for e in expenses}
    assert by_merchant["WAITROSE CANARY WHARF"]["category"] == "Groceries"
    assert by_merchant["AMZN MKTP UK"]["uncategorized"] is True

    # Categorize via triage and save a rule
    amzn_id = by_merchant["AMZN MKTP UK"]["id"]
    patched = client.patch(
        f"/api/v1/expenses/{amzn_id}",
        json={"category": "Shopping", "save_rule": True},
    )
    assert patched.status_code == 200
    assert patched.json()["uncategorized"] is False

    rules = client.get("/api/v1/category-rules").json()
    assert any(r["pattern"] == "AMZN" and r["category"] == "Shopping" for r in rules)


def test_portfolio_broker_csv_import_and_dedup(client: TestClient) -> None:
    port = client.post(
        "/api/v1/portfolios",
        json={"name": "Trading 212 ISA", "broker": "Trading 212"},
    ).json()

    t212_csv = (
        "Action,Time,Ticker,Name,No. of shares,Price / share,Currency (Price / share),ID,Result\n"
        "Market buy,2026-10-01 10:00:00,VUAG.L,Vanguard S&P 500,10,8000,GBX,T1,0\n"
        "Market buy,2026-11-01 10:00:00,MSFT_US_EQ,Microsoft,2,400,USD,T2,0\n"
    )
    first = client.post(
        f"/api/v1/portfolios/{port['id']}/import/csv",
        files={"file": ("t212.csv", t212_csv.encode("utf-8"), "text/csv")},
    )
    assert first.status_code == 200
    assert first.json()["imported_transactions"] == 2
    assert first.json()["holdings_count"] == 2

    # Re-importing same CSV should deduplicate by ID
    second = client.post(
        f"/api/v1/portfolios/{port['id']}/import/csv",
        files={"file": ("t212.csv", t212_csv.encode("utf-8"), "text/csv")},
    )
    assert second.status_code == 200
    assert second.json()["imported_transactions"] == 0

    unified = client.get("/api/v1/portfolios/unified", params={"currency": "GBP"}).json()
    assert len(unified["holdings"]) == 2
    vuag = next(h for h in unified["holdings"] if h["ticker"] == "VUAG.L")
    # 8000 GBX -> 80 GBP normalized!
    assert vuag["avg_cost"] == 80.0

    # Incremental merge must preserve existing manual holdings not present in a new CSV
    client.post(
        f"/api/v1/portfolios/{port['id']}/holdings",
        json={"ticker": "NVDA", "name": "NVIDIA", "shares": 10, "avg_cost": 100, "currency": "USD"},
    )
    inc_csv = (
        "Action,Time,Ticker,Name,No. of shares,Price / share,Currency (Price / share),"
        "ID,Result,Total,Currency (Total)\n"
        "Deposit,2026-11-14 09:00:00,,,,,,D1,0,5000,GBP\n"
        "Market buy,2026-11-15 10:00:00,AAPL,Apple,5,200,USD,T3,0,800,GBP\n"
    )
    inc = client.post(
        f"/api/v1/portfolios/{port['id']}/import/csv",
        files={"file": ("inc.csv", inc_csv.encode("utf-8"), "text/csv")},
    )
    assert inc.status_code == 200
    assert inc.json()["holdings_count"] == 4  # VUAG.L, MSFT, NVDA (preserved!), AAPL (added!)

    analytics = client.get(
        "/api/v1/portfolios/unified/analytics",
        params={"portfolio_id": port["id"], "currency": "GBP"},
    )
    assert analytics.status_code == 200
    body = analytics.json()
    assert body["has_data"] is True
    assert "sharpe_ratio" in body["metrics"]
    assert "sortino_ratio" in body["metrics"]
    assert "max_drawdown_pct" in body["metrics"]
    assert "beta" in body["metrics"]
    assert "beta_nasdaq" in body["metrics"]
    assert "nasdaq_return_1y_pct" in body["metrics"]
    assert "xirr_pct" in body["metrics"]
    assert body["methodology"]["mode"] == "twr_cashflow_adjusted"
    assert "nasdaq" in body["series"]
    assert body["pme"]["has_data"] is True
    assert len(body["pme"]["benchmarks"]) == 3

    analytics_all = client.get(
        "/api/v1/portfolios/unified/analytics",
        params={"portfolio_id": port["id"], "currency": "GBP", "horizon": "all"},
    )
    assert analytics_all.status_code == 200
    assert analytics_all.json()["methodology"]["horizon"] == "all"

    trades_resp = client.get(
        "/api/v1/portfolios/unified/trades",
        params={"portfolio_id": port["id"], "currency": "GBP", "action": "buy", "page": 1},
    )
    assert trades_resp.status_code == 200
    tdata = trades_resp.json()
    assert tdata["total"] >= 3
    assert tdata["page"] == 1
    assert all(item["kind"] == "buy" for item in tdata["items"])

    dep_resp = client.get(
        "/api/v1/portfolios/unified/trades",
        params={"portfolio_id": port["id"], "currency": "GBP", "action": "deposit"},
    )
    assert dep_resp.status_code == 200
    assert dep_resp.json()["total"] == 1
    assert dep_resp.json()["items"][0]["total"] == 5000.0

    # Manual buy + sell updates holding & realized P&L cleanly
    manual_buy = client.post(
        f"/api/v1/portfolios/{port['id']}/trades",
        json={"action": "buy", "ticker": "META", "shares": 2, "price": 500, "currency": "USD"},
    )
    assert manual_buy.status_code == 200
    manual_sell = client.post(
        f"/api/v1/portfolios/{port['id']}/trades",
        json={"action": "sell", "ticker": "META", "shares": 1, "price": 600, "currency": "USD"},
    )
    assert manual_sell.status_code == 200
    assert manual_sell.json()["realized_pnl_gbp"] > 0

    assert "net_total_pnl" in body["actual_return"]
    assert "uk_tax" in body
    assert body["uk_tax"]["isa_allowance"] == 20000.0
    assert body["uk_tax"]["isa_used"] == 5000.0  # D1 deposit in Trading 212 ISA!
    assert body["uk_tax"]["cgt_allowance"] == 3000.0

    # Regression: uploading 2026 Schwab CSV first and older 2025 CSV second sums all vests
    rsu_port = client.post(
        "/api/v1/portfolios", json={"name": "Google RSU", "broker": "Schwab"}
    ).json()
    csv_2026 = (
        "Date,Action,Symbol,Description,Quantity,NetSharesDeposited,FairMarketValuePrice,AwardId,Amount\n"
        "06/29/2026,Deposit,GOOG,RS,10,6.209,$345.04,C1,$2142.35\n"
        "12/14/2026,Dividend,GOOG,Credit,,,,,$23.45\n"
    )
    csv_2025 = (
        "Date,Action,Symbol,Description,Quantity,NetSharesDeposited,FairMarketValuePrice,AwardId,Amount\n"
        "08/27/2025,Deposit,GOOG,RS,20,14.256,$206.72,C1,$2947.00\n"
    )
    r1 = client.post(
        f"/api/v1/portfolios/{rsu_port['id']}/import/csv",
        files={"file": ("2026.csv", csv_2026.encode("utf-8"), "text/csv")},
    )
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/v1/portfolios/{rsu_port['id']}/import/csv",
        files={"file": ("2025.csv", csv_2025.encode("utf-8"), "text/csv")},
    )
    assert r2.status_code == 200
    detail = client.get(f"/api/v1/portfolios/{rsu_port['id']}").json()
    assert len(detail["holdings"]) == 1
    assert abs(detail["holdings"][0]["shares"] - 20.465) < 1e-4
    assert detail["holdings"][0]["name"] == "GOOG"

    # Bulk manual trades endpoint sorts chronologically (buy before sell) in 1 call
    bulk_res = client.post(
        f"/api/v1/portfolios/{rsu_port['id']}/trades/bulk",
        json={
            "trades": [
                {
                    "action": "sell",
                    "ticker": "PPFCF",
                    "name": "Parag Parikh Flexi Cap",
                    "shares": 10,
                    "price": 80,
                    "currency": "INR",
                    "executed_at": "2026-12-10",
                },
                {
                    "action": "buy",
                    "ticker": "PPFCF",
                    "name": "Parag Parikh Flexi Cap",
                    "shares": 25,
                    "price": 70,
                    "currency": "INR",
                    "executed_at": "2026-11-10",
                },
            ]
        },
    )
    assert bulk_res.status_code == 200
    assert bulk_res.json()["count"] == 2
    assert bulk_res.json()["realized_pnl_gbp"] > 0
    detail2 = client.get(f"/api/v1/portfolios/{rsu_port['id']}").json()
    ppfcf = next(h for h in detail2["holdings"] if h["ticker"] == "PPFCF")
    assert abs(ppfcf["shares"] - 15.0) < 1e-4

    tax_resp = client.get("/api/v1/tax/uk-summary")
    assert tax_resp.status_code == 200
    assert tax_resp.json()["isa_used"] == 5000.0

    bf = client.post("/api/v1/net-worth/backfill", params={"months": 6})
    assert bf.status_code == 200
    assert bf.json()["created_snapshots"] >= 1

    # Schwab Equity Awards Center 2-row parent/child RSU Lapse CSV (NetSharesDeposited + FMV)
    schwab_port = client.post(
        "/api/v1/portfolios",
        json={"name": "Meta Schwab RSU", "broker": "Charles Schwab"},
    ).json()
    schwab_csv = (
        '"Date","Action","Symbol","Description","Quantity","FeesAndCommissions",'
        '"DisbursementElection","Amount","AwardDate","AwardId","FairMarketValuePrice",'
        '"SalePrice","SharesSoldWithheldForTaxes","NetSharesDeposited","Taxes"\n'
        '"11/15/2026","Lapse","META","Restricted Stock Lapse","4","","","","","","","","","",""\n'
        '"","","","","","","","","03/20/2026","201915467","$641.69","","2","2","$1,206.38"\n'
        '"11/15/2026","Lapse","META","Restricted Stock Lapse","18","","","","","","","","","",""\n'
        '"","","","","","","","","07/21/2025","201846995","$641.69","","9","9","$5,428.70"\n'
    )
    sw = client.post(
        f"/api/v1/portfolios/{schwab_port['id']}/import/csv",
        files={"file": ("schwab.csv", schwab_csv.encode("utf-8"), "text/csv")},
    )
    assert sw.status_code == 200
    assert sw.json()["imported_transactions"] == 2
    detail = client.get(f"/api/v1/portfolios/{schwab_port['id']}").json()
    meta_h = next(h for h in detail["holdings"] if h["ticker"] == "META")
    assert meta_h["shares"] == 11.0  # NetSharesDeposited (2+9), NOT gross 22!
    assert meta_h["avg_cost"] == 641.69  # FairMarketValuePrice from child row!

    # Re-importing same Schwab CSV must deduplicate 100% by AwardId
    sw_dup = client.post(
        f"/api/v1/portfolios/{schwab_port['id']}/import/csv",
        files={"file": ("schwab.csv", schwab_csv.encode("utf-8"), "text/csv")},
    )
    assert sw_dup.status_code == 200
    assert sw_dup.json()["imported_transactions"] == 0
    assert "all_time_pnl" in body["realized"]
    assert "ytd_pnl" in body["realized"]


def test_goals_and_automations_end_to_end(client: TestClient) -> None:
    goal = client.post(
        "/api/v1/goals",
        json={
            "title": "House Deposit",
            "target_amount": 50000,
            "current_amount": 10000,
            "currency": "GBP",
            "target_date": "2028-06-01",
            "linked_account_ids": ["acc_1"],
            "linked_portfolio_ids": ["port_1"],
        },
    ).json()
    assert goal["linked_account_ids"] == ["acc_1"]
    assert goal["linked_portfolio_ids"] == ["port_1"]

    updated = client.patch(
        f"/api/v1/goals/{goal['id']}",
        json={"linked_portfolio_ids": ["port_1", "port_2"]},
    )
    assert updated.status_code == 200
    assert updated.json()["linked_portfolio_ids"] == ["port_1", "port_2"]

    contrib = client.post(
        f"/api/v1/goals/{goal['id']}/contributions",
        json={"amount": 1500, "currency": "GBP", "note": "Nov save"},
    )
    assert contrib.status_code == 200
    assert contrib.json()["goal"]["current_gbp"] == 11500.0

    autos = client.get("/api/v1/automations").json()
    assert len(autos) == 4

    run = client.post("/api/v1/automations/nightly_snapshot/run")
    assert run.status_code == 200
    assert "net_worth_gbp" in run.json()["result"]

    digest_run = client.post("/api/v1/automations/monthly_digest/run")
    assert digest_run.status_code == 200
    assert "spend_gbp" in digest_run.json()["result"]

    latest = client.get("/api/v1/digests/latest")
    assert latest.status_code == 200
    assert latest.json()["has_digest"] is True

    boot = client.get("/api/v1/bootstrap")
    assert boot.status_code == 200
    b = boot.json()
    assert "me" in b and "accounts" in b and "unified" in b and "net_worth_history" in b
    assert b["latest_digest"]["has_digest"] is True
