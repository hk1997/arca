"""End-to-end tests for Remote Streamable HTTP MCP (`/mcp`) and OAuth 2.1 + PKCE + DCR."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


def _pkce_pair() -> tuple[str, str]:
    verifier = "arca-test-pkce-verifier-0123456789abcdefghijklmnopqrstuvwxyz"
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _extract_csrf(html_body: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_body)
    assert match, "csrf_token hidden input not found in consent HTML"
    return match.group(1)


def test_oauth_discovery_and_mcp_401_challenge(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://arca.hardikkhandelwal.com")
    get_settings.cache_clear()

    # 1. Protected resource metadata (both RFC 9728 paths)
    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        r = client.get(path)
        assert r.status_code == 200
        data = r.json()
        assert data["resource"] == "https://arca.hardikkhandelwal.com/mcp"
        assert data["authorization_servers"] == ["https://arca.hardikkhandelwal.com"]

    # 2. Authorization server metadata (RFC 8414)
    r = client.get("/.well-known/oauth-authorization-server")
    assert r.status_code == 200
    meta = r.json()
    assert meta["issuer"] == "https://arca.hardikkhandelwal.com"
    assert meta["authorization_endpoint"] == "https://arca.hardikkhandelwal.com/oauth/authorize"
    assert meta["token_endpoint"] == "https://arca.hardikkhandelwal.com/oauth/token"
    assert meta["registration_endpoint"] == "https://arca.hardikkhandelwal.com/oauth/register"
    assert meta["code_challenge_methods_supported"] == ["S256"]

    # 3. Unauthenticated POST & GET /mcp return 401 + RFC 9728 WWW-Authenticate header
    for method in ("POST", "GET"):
        res = client.request(
            method,
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"} if method == "POST" else None,
        )
        assert res.status_code == 401
        www = res.headers.get("www-authenticate", "")
        assert "Bearer" in www
        assert (
            'resource_metadata="https://arca.hardikkhandelwal.com/.well-known/oauth-protected-resource"'
            in www
        )


def test_full_oauth_pkce_dcr_and_streamable_mcp_lifecycle(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://arca.hardikkhandelwal.com")
    get_settings.cache_clear()

    # Seed an account and create a Personal API key for the test user
    acc = client.post(
        "/api/v1/accounts",
        json={
            "name": "HSBC Saver",
            "institution": "HSBC",
            "classification": "asset",
            "account_class": "cash",
            "balance": 15000.0,
            "currency": "GBP",
        },
    )
    assert acc.status_code == 200

    key_resp = client.post("/api/v1/api-keys", json={"name": "OAuth Consent Key"})
    assert key_resp.status_code == 200
    raw_api_key = key_resp.json()["api_key"]

    # 1. Dynamic Client Registration (RFC 7591)
    bad_dcr = client.post(
        "/oauth/register",
        json={"client_name": "Evil", "redirect_uris": ["javascript:alert(1)"]},
    )
    assert bad_dcr.status_code == 400

    dcr = client.post(
        "/oauth/register",
        json={
            "client_name": "Gemini App",
            "redirect_uris": ["https://gemini.google.com/oauth/callback"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert dcr.status_code == 201
    client_id = dcr.json()["client_id"]
    assert client_id.startswith("arca_cli_")

    # 2. Authorize GET -> renders consent page with CSRF nonce
    verifier, challenge = _pkce_pair()
    auth_get = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://gemini.google.com/oauth/callback",
            "scope": "arca:read arca:write",
            "state": "xyz-state-123",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": "https://arca.hardikkhandelwal.com/mcp",
        },
        follow_redirects=False,
    )
    assert auth_get.status_code == 200
    assert "Authorize Gemini App" in auth_get.text
    csrf_token = _extract_csrf(auth_get.text)

    # 3. Approve via API key tab -> 302 back to Gemini callback with code + state
    auth_post = client.post(
        "/oauth/authorize",
        data={
            "csrf_token": csrf_token,
            "auth_action": "api_key",
            "api_key": raw_api_key,
        },
        follow_redirects=False,
    )
    assert auth_post.status_code == 302
    loc = urlparse(auth_post.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://gemini.google.com/oauth/callback"
    qs = parse_qs(loc.query)
    assert qs["state"] == ["xyz-state-123"]
    code = qs["code"][0]

    # 4. Wrong PKCE verifier fails (and consumes the single-use code!)
    # First test a fresh flow for valid exchange
    auth_get2 = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://gemini.google.com/oauth/callback",
            "scope": "arca:read arca:write",
            "state": "s2",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )
    auth_post2 = client.post(
        "/oauth/authorize",
        data={
            "csrf_token": _extract_csrf(auth_get2.text),
            "auth_action": "api_key",
            "api_key": raw_api_key,
        },
        follow_redirects=False,
    )
    code2 = parse_qs(urlparse(auth_post2.headers["location"]).query)["code"][0]

    bad_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "redirect_uri": "https://gemini.google.com/oauth/callback",
            "code": code,
            "code_verifier": "wrong-verifier-000000000000000000000000000000000000000",
        },
    )
    assert bad_tok.status_code == 400
    assert bad_tok.json()["error"] == "invalid_grant"

    # Valid PKCE exchange on code2
    tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "redirect_uri": "https://gemini.google.com/oauth/callback",
            "code": code2,
            "code_verifier": verifier,
        },
    )
    assert tok.status_code == 200
    tok_data = tok.json()
    access_token = tok_data["access_token"]
    refresh_token = tok_data["refresh_token"]
    assert access_token.startswith("arca_at_")
    assert refresh_token.startswith("arca_rt_")
    assert tok_data["token_type"] == "Bearer"

    # Replaying code2 fails
    replay = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "redirect_uri": "https://gemini.google.com/oauth/callback",
            "code": code2,
            "code_verifier": verifier,
        },
    )
    assert replay.status_code == 400

    # 5. Streamable HTTP MCP JSON-RPC lifecycle using OAuth Bearer token
    headers = {"Authorization": f"Bearer {access_token}"}

    init_res = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
        },
    )
    assert init_res.status_code == 200
    assert init_res.headers.get("mcp-session-id", "").startswith("arca_sess_")
    assert init_res.json()["result"]["protocolVersion"] == "2025-06-18"
    assert init_res.json()["result"]["serverInfo"]["name"] == "arca"

    # Notification returns 202 Accepted
    notif_res = client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notif_res.status_code == 202

    # tools/list returns all 51 remote tools with readOnlyHint/destructiveHint annotations
    list_res = client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert list_res.status_code == 200
    tools = list_res.json()["result"]["tools"]
    assert len(tools) == 51
    tool_map = {t["name"]: t for t in tools}
    assert tool_map["get_goal_map"]["annotations"]["readOnlyHint"] is True
    assert tool_map["get_goal_map"]["annotations"]["destructiveHint"] is False
    assert tool_map["get_goal_map"]["annotations"]["idempotentHint"] is True
    assert tool_map["upsert_goal_node"]["annotations"]["readOnlyHint"] is False
    assert tool_map["upsert_goal_node"]["annotations"]["destructiveHint"] is False
    assert tool_map["upsert_goal_node"]["annotations"]["idempotentHint"] is True
    assert "nodes" in tool_map["upsert_goal_node"]["inputSchema"]["properties"]
    assert "binding" in tool_map["upsert_goal_node"]["inputSchema"]["properties"]
    assert tool_map["delete_goal_node"]["annotations"]["readOnlyHint"] is False
    assert tool_map["delete_goal_node"]["annotations"]["destructiveHint"] is True
    assert tool_map["delete_goal_node"]["annotations"]["idempotentHint"] is True
    # Phase 2 Huberman Focus Execution MCP tools
    assert tool_map["log_focus_sprint"]["annotations"]["readOnlyHint"] is False
    assert tool_map["log_focus_sprint"]["annotations"]["destructiveHint"] is False
    assert tool_map["log_focus_sprint"]["annotations"]["idempotentHint"] is False
    assert tool_map["get_focus_telemetry"]["annotations"]["readOnlyHint"] is True
    assert tool_map["get_focus_telemetry"]["annotations"]["destructiveHint"] is False
    assert tool_map["get_focus_telemetry"]["annotations"]["idempotentHint"] is True
    assert tool_map["update_milestone_premortem"]["annotations"]["readOnlyHint"] is False
    assert tool_map["update_milestone_premortem"]["annotations"]["destructiveHint"] is False
    assert tool_map["update_milestone_premortem"]["annotations"]["idempotentHint"] is True
    # Phase 3 HBR Strategy, Alignment Lens & Executive Review MCP tools
    assert tool_map["get_goal_alignment_audit"]["annotations"]["readOnlyHint"] is True
    assert tool_map["get_goal_alignment_audit"]["annotations"]["destructiveHint"] is False
    assert tool_map["get_goal_alignment_audit"]["annotations"]["idempotentHint"] is True
    assert tool_map["resolve_orphan_todo"]["annotations"]["readOnlyHint"] is False
    assert tool_map["resolve_orphan_todo"]["annotations"]["destructiveHint"] is False
    assert tool_map["resolve_orphan_todo"]["annotations"]["idempotentHint"] is True
    assert tool_map["generate_executive_review"]["annotations"]["readOnlyHint"] is False
    assert tool_map["generate_executive_review"]["annotations"]["destructiveHint"] is False
    assert tool_map["generate_executive_review"]["annotations"]["idempotentHint"] is False
    # Strict Gemini JSON Schema check on Goal Mind Map, Focus & HBR Strategy tools
    for gm_tool in (
        "get_goal_map",
        "upsert_goal_node",
        "delete_goal_node",
        "log_focus_sprint",
        "get_focus_telemetry",
        "update_milestone_premortem",
        "get_goal_alignment_audit",
        "resolve_orphan_todo",
        "generate_executive_review",
        "docs_search",
        "docs_get_brief",
        "docs_expiring",
        "docs_upsert_metadata",
    ):
        schema_str = json.dumps(tool_map[gm_tool]["inputSchema"])
        for forbidden in ("anyOf", "oneOf", "$defs", "$ref", "additionalProperties"):
            assert forbidden not in schema_str, f"{forbidden} found in {gm_tool} schema"
    assert tool_map["docs_search"]["annotations"]["readOnlyHint"] is True
    assert tool_map["docs_get_brief"]["annotations"]["readOnlyHint"] is True
    assert tool_map["docs_expiring"]["annotations"]["readOnlyHint"] is True
    assert tool_map["docs_upsert_metadata"]["annotations"]["readOnlyHint"] is False
    assert tool_map["docs_upsert_metadata"]["annotations"]["idempotentHint"] is True
    assert tool_map["docs_upsert_metadata"]["annotations"]["destructiveHint"] is False
    assert tool_map["request_arca_feature"]["annotations"]["readOnlyHint"] is False
    assert tool_map["list_feature_requests"]["annotations"]["readOnlyHint"] is True
    assert tool_map["manage_feature_request"]["annotations"]["readOnlyHint"] is False
    assert tool_map["get_daily_snapshot"]["annotations"]["readOnlyHint"] is True
    assert tool_map["get_tracked_portfolios"]["annotations"]["readOnlyHint"] is True
    assert tool_map["get_research_brief"]["annotations"]["readOnlyHint"] is True
    assert tool_map["brain_synthesis_inbox"]["annotations"]["readOnlyHint"] is True
    assert tool_map["brain_commit_synthesis"]["annotations"]["idempotentHint"] is True
    assert tool_map["get_net_worth"]["annotations"]["readOnlyHint"] is True
    assert tool_map["vault_list_labels"]["annotations"]["readOnlyHint"] is True
    assert tool_map["vault_upsert"]["annotations"]["readOnlyHint"] is False
    assert tool_map["create_portfolio"]["annotations"]["readOnlyHint"] is False
    assert tool_map["list_category_rules"]["annotations"]["readOnlyHint"] is True
    assert tool_map["brain_briefing"]["annotations"]["readOnlyHint"] is True
    assert tool_map["brain_search"]["annotations"]["readOnlyHint"] is True
    assert tool_map["add_expense"]["annotations"]["readOnlyHint"] is False
    assert tool_map["log_account_transaction"]["annotations"]["readOnlyHint"] is False
    assert tool_map["log_expenses_bulk"]["annotations"]["readOnlyHint"] is False
    assert tool_map["brain_upsert"]["annotations"]["readOnlyHint"] is False
    assert tool_map["delete_expense"]["annotations"]["destructiveHint"] is True
    assert tool_map["delete_expense"]["annotations"]["idempotentHint"] is True
    assert "expense_ids" in tool_map["delete_expense"]["inputSchema"]["properties"]
    assert "required" not in tool_map["delete_expense"]["inputSchema"]
    update_props = tool_map["update_expense"]["inputSchema"]["properties"]
    assert "items" in update_props
    assert "is_refund" in update_props
    assert "entry_type" in update_props
    assert "required" not in tool_map["update_expense"]["inputSchema"]
    assert "exclusiveMinimum" not in update_props["amount"]
    assert "is_refund" in tool_map["add_expense"]["inputSchema"]["properties"]
    assert "entry_type" in tool_map["add_expense"]["inputSchema"]["properties"]
    assert "exclusiveMinimum" not in tool_map["add_expense"]["inputSchema"]["properties"]["amount"]
    bulk_item_props = tool_map["log_expenses_bulk"]["inputSchema"]["properties"]["items"]["items"][
        "properties"
    ]
    assert "is_refund" in bulk_item_props
    assert "entry_type" in bulk_item_props
    assert "exclusiveMinimum" not in bulk_item_props["amount"]
    assert tool_map["brain_delete"]["annotations"]["destructiveHint"] is True
    assert tool_map["delete_trade"]["annotations"]["destructiveHint"] is True
    assert tool_map["delete_trade"]["annotations"]["idempotentHint"] is True
    assert tool_map["delete_trade"]["annotations"]["readOnlyHint"] is False
    assert tool_map["move_trade"]["annotations"]["destructiveHint"] is False
    assert tool_map["move_trade"]["annotations"]["idempotentHint"] is False
    assert tool_map["move_trade"]["annotations"]["readOnlyHint"] is False
    assert "external_id" in tool_map["record_trade"]["inputSchema"]["properties"]
    assert (
        "external_id"
        in tool_map["record_trade"]["inputSchema"]["properties"]["trades"]["items"]["properties"]
    )

    # Call get_net_worth
    nw_res = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_net_worth", "arguments": {"currency": "GBP"}},
        },
    )
    assert nw_res.status_code == 200
    nw_payload = json.loads(nw_res.json()["result"]["content"][0]["text"])
    assert nw_payload["net_worth"] == 15000.0
    assert nw_res.json()["result"]["structuredContent"]["net_worth"] == 15000.0

    # Call add_expense + list_expenses
    exp_res = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "add_expense",
                "arguments": {"merchant": "Dishoom", "amount": 42.5, "category": "Outing"},
            },
        },
    )
    assert exp_res.status_code == 200
    assert exp_res.json()["result"]["isError"] is False

    list_exp = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "list_expenses", "arguments": {}},
        },
    )
    assert list_exp.status_code == 200
    exp_data = json.loads(list_exp.json()["result"]["content"][0]["text"])
    assert exp_data["count"] == 1
    assert exp_data["total_gbp"] == 42.5

    # Refresh token rotates cleanly
    ref_res = client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh_token,
        },
    )
    assert ref_res.status_code == 200
    new_access = ref_res.json()["access_token"]
    assert new_access.startswith("arca_at_")

    # Connected AI Clients list shows Gemini App; 1-tap revoke kills access immediately
    clients_res = client.get("/api/v1/oauth/clients")
    assert clients_res.status_code == 200
    connected = clients_res.json()
    assert any(c["client_id"] == client_id and c["client_name"] == "Gemini App" for c in connected)

    revoke_client = client.delete(f"/api/v1/oauth/clients/{client_id}")
    assert revoke_client.status_code == 200
    assert revoke_client.json()["status"] == "revoked"
    assert client.get("/api/v1/oauth/clients").json() == []

    after_rev = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {new_access}"},
        json={"jsonrpc": "2.0", "id": 6, "method": "ping"},
    )
    assert after_rev.status_code == 401


def test_oauth_cognito_otp_flow(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COGNITO_CLIENT_ID", "test-client-id")
    get_settings.cache_clear()

    def fake_cognito(target: str, payload: dict[str, object]) -> dict[str, object]:
        if target == "InitiateAuth":
            assert payload["AuthFlow"] == "USER_AUTH"
            return {"Session": "cog-sess-1", "ChallengeParameters": {"USERNAME": "u1"}}
        if target == "RespondToAuthChallenge":
            assert payload["ChallengeResponses"]["EMAIL_OTP_CODE"] == "654321"
            return {"AuthenticationResult": {"AccessToken": "cog-access-tok"}}
        if target == "GetUser":
            return {
                "Username": "u1",
                "UserAttributes": [
                    {"Name": "sub", "Value": "cognito-sub-123"},
                    {"Name": "email", "Value": "hardik@example.com"},
                ],
            }
        raise AssertionError(f"Unexpected Cognito call: {target}")

    monkeypatch.setattr("app.modules.oauth._cognito_call", fake_cognito)

    dcr = client.post(
        "/oauth/register",
        json={"client_name": "Gemini Mobile", "redirect_uris": ["https://gemini.google.com/cb"]},
    )
    cid = dcr.json()["client_id"]
    verifier, challenge = _pkce_pair()

    g = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": "https://gemini.google.com/cb",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    csrf = _extract_csrf(g.text)

    # Step 1: request OTP email
    s1 = client.post(
        "/oauth/authorize",
        data={"csrf_token": csrf, "auth_action": "send_otp", "email": "hardik@example.com"},
    )
    assert s1.status_code == 200
    assert "6-digit login code" in s1.text

    # Step 2: verify OTP -> redirected with authorization code
    s2 = client.post(
        "/oauth/authorize",
        data={"csrf_token": csrf, "auth_action": "verify_otp", "otp_code": "654321"},
        follow_redirects=False,
    )
    assert s2.status_code == 302
    code = parse_qs(urlparse(s2.headers["location"]).query)["code"][0]

    tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": cid,
            "redirect_uri": "https://gemini.google.com/cb",
            "code": code,
            "code_verifier": verifier,
        },
    )
    assert tok.status_code == 200
    ping = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {tok.json()['access_token']}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )
    assert ping.status_code == 200
    assert ping.json()["result"] == {}


def test_remote_mcp_transaction_logging_tools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify account ledger txns, bulk expenses, dedup, auto-rules, edit/delete, and goals."""
    key_resp = client.post("/api/v1/api-keys", json={"name": "MCP Txn Test"})
    assert key_resp.status_code == 200
    headers = {"X-API-Key": key_resp.json()["api_key"]}

    def call_tool(req_id: int, name: str, arguments: dict[str, object]) -> dict[str, object]:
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
        assert body["isError"] is False, body
        return json.loads(body["content"][0]["text"])

    # Seed two accounts + a financial goal
    acc1 = client.post(
        "/api/v1/accounts",
        json={
            "name": "HSBC Current",
            "balance": 1000.0,
            "currency": "GBP",
            "account_class": "cash",
        },
    ).json()
    acc2 = client.post(
        "/api/v1/accounts",
        json={"name": "HSBC Saver", "balance": 2000.0, "currency": "GBP", "account_class": "cash"},
    ).json()
    goal = client.post(
        "/api/v1/goals",
        json={
            "title": "Winter Trip Fund",
            "target_amount": 3000.0,
            "current_amount": 500.0,
            "currency": "GBP",
            "target_date": "2026-12-31",
        },
    ).json()

    # 1. log_account_transaction (income + expense update live account balance)
    inc = call_tool(
        1,
        "log_account_transaction",
        {
            "account_id": acc1["id"],
            "amount": 3500.0,
            "transaction_type": "income",
            "category": "Salary",
            "description": "Nov Payroll",
            "date": "2026-11-28",
        },
    )
    assert inc["amount"] == 3500.0
    assert inc["account_balance"] == 4500.0

    debit = call_tool(
        2,
        "log_account_transaction",
        {
            "account_id": acc1["id"],
            "amount": 250.0,
            "transaction_type": "expense",
            "category": "Bills",
            "description": "Council Tax",
            "date": "2026-11-29",
        },
    )
    assert debit["amount"] == -250.0
    assert debit["account_balance"] == 4250.0

    # 2. log_transfer with explicit date
    tfr = call_tool(
        3,
        "log_transfer",
        {
            "from_account_id": acc1["id"],
            "to_account_id": acc2["id"],
            "amount": 500.0,
            "currency": "GBP",
            "note": "Monthly save",
            "date": "2026-11-30",
        },
    )
    assert tfr["from_account"]["balance"] == 3750.0
    assert tfr["to_account"]["balance"] == 2500.0
    assert tfr["out_tx"]["date"] == "2026-11-30"

    # 3. Category rule + list_category_rules + add_expense auto-categorization
    call_tool(4, "create_category_rule", {"pattern": "SAINSBURY|TESCO", "category": "Groceries"})
    rules = call_tool(5, "list_category_rules", {})
    assert any(r["category"] == "Groceries" for r in rules)

    auto_exp = call_tool(
        6,
        "add_expense",
        {
            "merchant": "SAINSBURYS LOCAL",
            "amount": 34.2,
            "currency": "GBP",
            "date": "2026-12-01",
            "is_joint": True,
        },
    )
    assert auto_exp["category"] == "Groceries"

    # 4. log_expenses_bulk (dedups SAINSBURYS LOCAL + auto-categorizes TESCO + logs Rent)
    bulk = call_tool(
        7,
        "log_expenses_bulk",
        {
            "items": [
                {
                    "merchant": "SAINSBURYS LOCAL",
                    "amount": 34.2,
                    "date": "2026-12-01",
                    "currency": "GBP",
                    "is_joint": True,
                },
                {
                    "merchant": "TESCO EXPRESS",
                    "amount": 18.5,
                    "date": "2026-12-01",
                    "currency": "GBP",
                    "is_joint": True,
                },
                {
                    "merchant": "Rent",
                    "amount": 1900.0,
                    "date": "2026-12-01",
                    "category": "Rent",
                    "currency": "GBP",
                    "is_joint": True,
                },
            ]
        },
    )
    assert bulk["imported"] == 2
    assert bulk["skipped_duplicates"] == 1
    assert bulk["uncategorized"] == 0

    # 5. update_expense + delete_expense
    listed = call_tool(8, "list_expenses", {"month": "2026-12"})
    assert listed["count"] == 3
    tesco = next(i for i in listed["items"] if i["merchant"] == "TESCO EXPRESS")
    assert tesco["category"] == "Groceries"

    updated = call_tool(
        9,
        "update_expense",
        {"expense_id": tesco["id"], "category": "Shopping", "amount": 20.0, "save_rule": True},
    )
    assert updated["category"] == "Shopping"
    assert updated["amount"] == 20.0

    deleted = call_tool(10, "delete_expense", {"expense_id": tesco["id"]})
    assert deleted["status"] == "deleted"
    after_del = call_tool(11, "list_expenses", {"month": "2026-12"})
    assert after_del["count"] == 2

    # 6. log_goal_contribution
    contrib = call_tool(
        12,
        "log_goal_contribution",
        {
            "goal_id": goal["id"],
            "amount": 250.0,
            "currency": "GBP",
            "note": "Dec savings",
            "date": "2026-12-01",
        },
    )
    assert contrib["goal"]["current_gbp"] == 750.0

    # 7. create_portfolio via MCP
    port = call_tool(
        13,
        "create_portfolio",
        {"name": "Vanguard SIPP", "broker": "Vanguard"},
    )
    assert port["id"].startswith("port_")
    assert port["name"] == "Vanguard SIPP"
    assert port["broker"] == "Vanguard"

    # 8. request_arca_feature + list_feature_requests + manage_feature_request via MCP
    feat = call_tool(
        14,
        "request_arca_feature",
        {
            "title": "Add dividend calendar view",
            "description": "Show upcoming dividends by month on InvestView.",
            "rationale": "Plan passive cashflow.",
            "acceptance_criteria": ["Monthly dividend bar chart renders"],
            "scope": ["backend", "frontend"],
            "mode": "plan_first",
        },
    )
    assert feat["id"].startswith("feat_")
    assert feat["status"] == "queued"

    feats_list = call_tool(15, "list_feature_requests", {"status": "queued"})
    assert feats_list["total"] == 1
    assert feats_list["items"][0]["id"] == feat["id"]

    approved = call_tool(
        16,
        "manage_feature_request",
        {"job_id": feat["id"], "action": "approve", "comment": "Ship it"},
    )
    assert approved["status"] == "approved"

    detail = call_tool(17, "list_feature_requests", {"job_id": feat["id"]})
    assert detail["id"] == feat["id"]
    assert detail["status"] == "approved"

    # 9. Goal Mind Map tools via MCP: batch create -> get_goal_map -> patch -> cascade delete
    gm_batch = call_tool(
        18,
        "upsert_goal_node",
        {
            "nodes": [
                {"id": "tmp_c", "tier": "core", "title": "2028 Vision"},
                {"id": "tmp_p", "tier": "pillar", "parent_id": "tmp_c", "title": "Wealth"},
                {
                    "id": "tmp_m",
                    "tier": "milestone",
                    "parent_id": "tmp_p",
                    "title": "Winter Trip Fund",
                    "binding": {"kind": "financial_goal", "entity_id": goal["id"]},
                },
            ]
        },
    )
    assert gm_batch["count"] == 3
    core_id = gm_batch["id_map"]["tmp_c"]
    ms_id = gm_batch["id_map"]["tmp_m"]

    gm_graph = call_tool(19, "get_goal_map", {"scope": "household", "currency": "GBP"})
    assert gm_graph["summary"]["total_nodes"] == 3
    ms_node = next(n for n in gm_graph["nodes"] if n["id"] == ms_id)
    # Goal has 750 / 3000 = 25.0%
    assert ms_node["telemetry"]["progress_pct"] == 25.0
    assert ms_node["health"] == "red"

    gm_patch = call_tool(
        20,
        "upsert_goal_node",
        {"id": ms_id, "title": "Winter Trip Fund Updated", "clear_binding": True},
    )
    assert gm_patch["title"] == "Winter Trip Fund Updated"
    assert gm_patch["binding"] is None

    # 10. Phase 2 Focus Execution MCP tools: premortem -> focus sprint -> telemetry
    premortem = call_tool(
        21,
        "update_milestone_premortem",
        {
            "node_id": ms_id,
            "likely_failure_point": "Impulse holiday spend derails monthly savings",
            "recovery_rule": "Freeze discretionary card for 7 days and automate top-up",
        },
    )
    assert premortem["likely_failure_point"] == "Impulse holiday spend derails monthly savings"
    assert "Freeze discretionary card" in premortem["recovery_rule"]

    leaf_node = call_tool(
        22,
        "upsert_goal_node",
        {
            "tier": "leaf",
            "parent_id": ms_id,
            "title": "Audit recurring subscriptions",
            "friction_level": "high",
            "scheduled_date": "2026-12-15",
        },
    )
    sprint_res = call_tool(
        23,
        "log_focus_sprint",
        {
            "node_id": leaf_node["id"],
            "duration_minutes": 90,
            "planned_minutes": 90,
            "date": "2026-12-15",
            "effort_rpe": 8,
            "friction_note": "Completed audit despite evening fatigue",
            "mark_leaf_done": True,
        },
    )
    assert sprint_res["sprint"]["duration_minutes"] == 90
    assert sprint_res["leaf_node"]["status"] == "completed"
    assert "triggered" in sprint_res["reinforcement"]

    tel_res = call_tool(
        24,
        "get_focus_telemetry",
        {"days": 14, "target_date": "2026-12-15", "scope": "solo"},
    )
    assert tel_res["summary"]["completed_sprints"] == 1
    assert tel_res["summary"]["total_focus_minutes"] == 90
    assert len(tel_res["friction_logs"]) == 1

    # 11. Phase 3 HBR Strategy MCP tools: audit, orphan resolve, review & Porter gate
    orphan_todo = call_tool(
        25,
        "brain_upsert",
        {
            "type": "todo",
            "title": "Sort random receipts",
            "visibility": "solo",
        },
    )
    audit_res = call_tool(
        26,
        "get_goal_alignment_audit",
        {"scope": "household", "currency": "GBP"},
    )
    assert audit_res["branch_allocation"]["active_count"] == 1
    assert audit_res["orphan_work"]["orphan_count"] == 1
    assert audit_res["orphan_work"]["orphan_todos"][0]["id"] == orphan_todo["id"]

    resolved_orphan = call_tool(
        27,
        "resolve_orphan_todo",
        {
            "brain_item_id": orphan_todo["id"],
            "action": "link",
            "goal_node_id": ms_id,
        },
    )
    assert resolved_orphan["status"] == "resolved"
    assert resolved_orphan["goal_node_id"] == ms_id

    review_res = call_tool(
        28,
        "generate_executive_review",
        {"quarter": "2026-Q4", "scope": "household", "save_to_brain": True},
    )
    assert review_res["quarter"] == "2026-Q4"
    assert review_res["brain_item_id"] is not None
    assert len(review_res["double_loop_questions"]) >= 1

    # Add 2 more active pillars (total 3) then verify 4th returns structured trade_off_gate_required
    call_tool(29, "upsert_goal_node", {"tier": "pillar", "parent_id": core_id, "title": "Health"})
    call_tool(30, "upsert_goal_node", {"tier": "pillar", "parent_id": core_id, "title": "Craft"})
    gate_res = call_tool(
        31,
        "upsert_goal_node",
        {"tier": "pillar", "parent_id": core_id, "title": "4th Pillar"},
    )
    assert gate_res["trade_off_gate_required"] is True
    assert gate_res["code"] == "TRADE_OFF_GATE_REQUIRED"
    assert len(gate_res["active_pillars"]) == 3

    gm_del = call_tool(32, "delete_goal_node", {"node_id": core_id, "cascade": True})
    assert gm_del["deleted_count"] == 6

    # 12. Document Hub MCP tools (docs_search, docs_get_brief, docs_expiring, docs_upsert_metadata)
    from datetime import UTC, datetime, timedelta

    import boto3

    bucket = "arca-mcp-test-docs"
    monkeypatch.setenv("MEDIA_BUCKET_NAME", bucket)
    get_settings.cache_clear()
    boto3.client("s3", region_name="eu-north-1").create_bucket(
        Bucket=bucket,
        CreateBucketConfiguration={"LocationConstraint": "eu-north-1"},
    )
    exp_soon = (datetime.now(UTC).date() + timedelta(days=25)).isoformat()
    up_doc = client.post(
        "/api/v1/documents/upload",
        files={"file": ("papa_sonet_policy.pdf", b"%PDF-1.4 sonet", "application/pdf")},
        data={
            "metadata": json.dumps(
                {
                    "title": "Kia Sonet Insurance",
                    "owner": "Ram Khandelwal",
                    "category": "Vehicles",
                    "tax_year": "2026-27",
                    "expiry_date": exp_soon,
                    "packets": ["Parents Essentials"],
                    "facts": {"policy_number": "POL-99887766"},
                    "search_keywords": ["papa", "sonet"],
                }
            ),
            "auto_extract": "false",
        },
    )
    assert up_doc.status_code == 200
    doc_id = up_doc.json()["id"]

    ds = call_tool(33, "docs_search", {"query": "papa sonet", "owner": "Parents"})
    assert ds["count"] == 1
    assert ds["items"][0]["facts"]["policy_number"] == "POL-99887766"

    dbrief = call_tool(34, "docs_get_brief", {"packet": "Parents Essentials"})
    assert dbrief["count"] == 1
    assert dbrief["documents"][0]["preview_url"] is not None

    dexp = call_tool(35, "docs_expiring", {"days": 90})
    assert dexp["count"] == 1
    assert dexp["within_30d_count"] == 1

    # Patch via docs_upsert_metadata (array facts + switch to mcp_masked)
    dupd = call_tool(
        36,
        "docs_upsert_metadata",
        {
            "doc_id": doc_id,
            "facts": [{"key": "reg_no", "value": "RJ14CX4490"}],
            "sensitivity": "mcp_masked",
            "verified": True,
        },
    )
    assert dupd["sensitivity"] == "mcp_masked"
    assert dupd["verified"] is True
    assert dupd["facts"]["policy_number"] == "****7766"
    assert dupd["facts"]["reg_no"] == "****4490"

    # Snapshot & brain_briefing both surface upcoming document expiries
    snap = call_tool(37, "get_daily_snapshot", {"scope": "household", "currency": "GBP"})
    assert snap["documents_expiring"]["count"] == 1
    assert snap["brain"]["documents_expiring"]["count"] == 1
