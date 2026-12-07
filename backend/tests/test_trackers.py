"""Tests for Wisdom Hatch Portfolio Tracker, Diff Engine, Research Signals & MCP tools."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.modules import trackers as tr_mod
from app.services.research_signals import extract_research_signals

SAMPLE_HTML_V1 = """
<html><body>
<h2>US Portfolio $1M</h2>
<table>
  <thead>
    <tr><th>Stock</th><th>Ticker</th><th>Allocation %</th><th>Status</th><th>Notes</th></tr>
  </thead>
  <tbody>
    <tr><td>Broadcom Inc</td><td>AVGO</td><td>8.5%</td><td>Accumulate</td><td>AI infra</td></tr>
    <tr><td>Meta Platforms</td><td>META</td><td>12.0%</td><td>Hold</td><td>Core position</td></tr>
    <tr><td>Alphabet</td><td>GOOGL</td><td>9.5%</td><td>Buy</td><td>Cloud growth</td></tr>
    <tr><td>Total</td><td></td><td>30.0%</td><td></td><td></td></tr>
  </tbody>
</table>
</body></html>
"""

SAMPLE_HTML_V2 = """
<html><body>
<h2>US Portfolio $1M</h2>
<table>
  <thead>
    <tr><th>Stock</th><th>Ticker</th><th>Allocation %</th><th>Status</th><th>Notes</th></tr>
  </thead>
  <tbody>
    <tr><td>Broadcom Inc</td><td>AVGO</td><td>10.5%</td><td>Buy on Dip</td><td>Reset</td></tr>
    <tr><td>Meta Platforms</td><td>META</td><td>12.0%</td><td>Hold</td><td>Core position</td></tr>
    <tr><td>Taiwan Semi (TSM)</td><td></td><td>6.0%</td><td>New Entry</td><td>Foundry moat</td></tr>
  </tbody>
</table>
</body></html>
"""


def test_research_signal_extraction_on_real_messages() -> None:
    sig1 = extract_research_signals(
        "Hi Folks, good morning. Stocks like AVGO are undergoing a valuation correction."
    )
    assert "AVGO" in sig1["tickers"]
    assert "valuation" in sig1["themes"]
    assert "correction" in sig1["themes"]
    assert "HI" not in sig1["tickers"]

    sig2 = extract_research_signals(
        "How is this different from BTC correction and $PLTR or Indian stocks SIP?"
    )
    assert "BTC" in sig2["tickers"]
    assert "PLTR" in sig2["tickers"]
    assert "SIP" not in sig2["tickers"]
    assert "india" in sig2["themes"]
    assert "sip" in sig2["themes"]


def test_html_table_parser_and_allocation_diff() -> None:
    p1 = tr_mod.parse_portfolio_tables_from_html(SAMPLE_HTML_V1)
    assert p1["tables_found"] == 1
    assert len(p1["holdings"]) == 3  # Total row skipped
    assert p1["holdings"][0]["ticker"] == "AVGO"
    assert p1["holdings"][0]["allocation_pct"] == 8.5

    p2 = tr_mod.parse_portfolio_tables_from_html(SAMPLE_HTML_V2)
    assert len(p2["holdings"]) == 3
    tsm = next(h for h in p2["holdings"] if h["ticker"] == "TSM")
    assert tsm["allocation_pct"] == 6.0

    diff = tr_mod.compute_allocation_diff(p1["holdings"], p2["holdings"])
    assert diff["has_changes"] is True
    assert [a["ticker"] for a in diff["added"]] == ["TSM"]
    assert [r["ticker"] for r in diff["removed"]] == ["GOOGL"]
    assert len(diff["changed"]) == 1
    assert diff["changed"][0]["ticker"] == "AVGO"
    assert diff["changed"][0]["delta_pct"] == 2.0
    assert diff["unchanged_count"] == 1


def test_tracker_sync_diff_overlap_research_brief_and_mcp(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bootstrap household, add user holding in META, and add a Brain research note on AVGO
    assert client.get("/api/v1/bootstrap").status_code == 200
    p_resp = client.post("/api/v1/portfolios", json={"name": "IBKR", "broker": "IBKR"})
    assert p_resp.status_code == 200
    pid = p_resp.json()["id"]
    h_resp = client.post(
        f"/api/v1/portfolios/{pid}/holdings",
        json={
            "ticker": "META",
            "name": "Meta Platforms",
            "shares": 10,
            "avg_cost": 500,
            "currency": "USD",
            "market": "US",
        },
    )
    assert h_resp.status_code == 200

    note_resp = client.post(
        "/api/v1/brain/items",
        json={
            "type": "memory",
            "title": "AVGO valuation correction note",
            "content": "Akshat flagged AVGO pullback as long-term opportunity",
            "tags": ["whatsapp", "research"],
            "visibility": "solo",
            "source": "whatsapp",
            "metadata": {"tickers": ["AVGO"], "themes": ["valuation", "correction"]},
        },
    )
    assert note_resp.status_code == 200

    # SSRF allowlist rejects non-wisdomhatch URLs
    bad_url = client.put(
        "/api/v1/trackers/config",
        json={
            "portfolios": [
                {"name": "Evil", "url": "https://169.254.169.254/latest/meta-data/"}
            ]
        },
    )
    assert bad_url.status_code == 400

    # Save valid credentials & single portfolio URL
    upd = client.put(
        "/api/v1/trackers/config",
        json={
            "username": "hardik@example.com",
            "password": "super-secret-password",
            "portfolios": [
                {
                    "slug": "akshat-us-portfolio",
                    "name": "Akshat US Portfolio",
                    "url": "https://wisdomhatch.com/akshat-us-portfolio/",
                    "enabled": True,
                }
            ],
        },
    )
    assert upd.status_code == 200
    upd_json = upd.json()
    assert upd_json["has_credentials"] is True
    assert "super-secret-password" not in json.dumps(upd_json)
    assert "hardik@example.com" not in json.dumps(upd_json)

    # API key must be rejected (403) on credentials config & sync
    key_resp = client.post("/api/v1/api-keys", json={"name": "mcp-test"})
    api_key = key_resp.json()["api_key"]
    assert (
        client.get(
            "/api/key/v1/trackers/config",
            headers={"X-API-Key": api_key},
        ).status_code
        == 403
    )

    # Mock authenticated Wisdom Hatch fetch: first V1, then V2
    html_state = {"body": SAMPLE_HTML_V1}
    monkeypatch.setattr(
        tr_mod,
        "_authenticate_wisdomhatch_client",
        lambda _c, **_kw: (True, html_state["body"], ""),
    )

    sync1 = client.post("/api/v1/trackers/sync")
    assert sync1.status_code == 200
    assert sync1.json()["synced"] == 1
    assert sync1.json()["changes_detected"] == 0

    html_state["body"] = SAMPLE_HTML_V2
    sync2 = client.post("/api/v1/trackers/sync")
    assert sync2.status_code == 200
    assert sync2.json()["synced"] == 1
    assert sync2.json()["changes_detected"] == 1

    # Verify /api/v1/trackers returns snapshots, diffs, and META overlap
    tr_data = client.get("/api/v1/trackers").json()
    assert len(tr_data["recent_diffs"]) == 1
    assert tr_data["comparison"]["overlap_count"] == 1
    assert tr_data["comparison"]["overlap"][0]["ticker"] == "META"

    # Verify /api/v1/research/brief?ticker=AVGO combines tracked allocation + diff + WhatsApp note
    brief = client.get("/api/v1/research/brief", params={"ticker": "AVGO"}).json()
    assert len(brief["tracked_allocations"]) == 1
    assert brief["tracked_allocations"][0]["allocation_pct"] == 10.5
    assert len(brief["recent_allocation_diffs"]) == 1
    assert brief["research_notes_count"] == 1

    # Verify remote MCP tools work via API Key
    mcp_res = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_research_brief", "arguments": {"ticker": "AVGO"}},
        },
    )
    assert mcp_res.status_code == 200
    payload = mcp_res.json()["result"]["structuredContent"]
    assert payload["ticker"] == "AVGO"
    assert len(payload["tracked_allocations"]) == 1

    mcp_tr = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_tracked_portfolios", "arguments": {}},
        },
    )
    assert mcp_tr.status_code == 200
    tr_payload = mcp_tr.json()["result"]["structuredContent"]
    assert tr_payload["comparison"]["overlap_count"] == 1


def test_parse_wisdomhatch_wp_json_bootstrap() -> None:
    parsed = tr_mod.parse_dashboard_bootstrap_json(
        {
            "portfolio": [
                {
                    "Ticker": "AVGO",
                    "Name": "Broadcom Inc",
                    "Qty": 23,
                    "Avg Buy Price (P/S)": 314.93,
                    "LTP": 360.0,
                    "Buy Value": 7243.39,
                    "Present Value": 8280.0,
                    "P&L (%)": 14.31,
                    "Allocation (%)": 3.09,
                }
            ],
            "summary": [
                {
                    "Invested Amount": 1463045.6,
                    "Current Value": 1464820.4,
                    "Cash Position": 336954.37,
                    "Cash Position (as %)": 18.72,
                    "Realized_P&L": 244085.42,
                }
            ],
            "notifications": [
                {
                    "Ticker": "AVGO",
                    "TickerImg": "data:image/jpeg;base64,HUGEBLOB",
                    "Buy or Sell": "Bought",
                    "Average Price": 314.93,
                    "Total Investment": 7243.39,
                    "Allocation": 3.09,
                    "Content": "Bought 23 shares of Broadcom Inc (AVGO)",
                    "Date": "04/12/2026",
                }
            ],
        }
    )
    assert parsed["tables_found"] == 1
    assert parsed["holdings"][0]["ticker"] == "AVGO"
    assert parsed["holdings"][0]["allocation_pct"] == 3.09
    assert parsed["summary"]["cash_pct"] == 18.72
    assert len(parsed["recent_trades"]) == 1
    assert "TickerImg" not in parsed["recent_trades"][0]

