"""Unit tests for local stdio `arca-mcp` feature tools and remote/local MCP parity."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from arca_mcp import server


def test_local_mcp_feature_tools_and_url_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    server.request_arca_feature(
        title="Add widget",
        description="Show widget",
        mode="plan_first",
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/dev/jobs"
    assert calls[-1][2]["source"] == "cli"  # type: ignore[index]

    # Whitespace job_id falls back to list endpoint instead of GET /dev/jobs/
    server.list_feature_requests(job_id="   ", status="queued", limit=999)
    assert calls[-1][0] == "GET"
    assert calls[-1][1] == "/dev/jobs"
    assert calls[-1][2] == {"limit": 50, "status": "queued"}

    # Special characters in job_id are URL-encoded safely
    server.list_feature_requests(job_id="feat/../../evil")
    assert calls[-1][1] == "/dev/jobs/feat%2F..%2F..%2Fevil"

    server.manage_feature_request(job_id="feat_123", action="approve", comment="LGTM")
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/dev/jobs/feat_123/action"
    assert calls[-1][2] == {"action": "approve", "comment": "LGTM"}

    with pytest.raises(ValueError, match="job_id is required"):
        server.manage_feature_request(job_id="   ", action="cancel")


def test_local_mcp_missing_api_key_and_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARCA_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ARCA_API_KEY"):
        server._headers()

    monkeypatch.setenv("ARCA_API_KEY", "arca_test_key")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=json.dumps({"detail": "Forbidden"}))

    orig_client = httpx.Client

    def mock_client(*_args: Any, **_kwargs: Any) -> httpx.Client:
        return orig_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", mock_client)
    with pytest.raises(RuntimeError, match="403"):
        server.list_feature_requests()


def test_remote_and_local_mcp_feature_tool_parity() -> None:
    remote_file = Path(__file__).resolve().parents[2] / "backend/app/modules/mcp_remote.py"
    source = remote_file.read_text(encoding="utf-8")
    remote_names = set(re.findall(r'"name":\s*"([a-z0-9_]+)"', source))
    for name in (
        "request_arca_feature",
        "list_feature_requests",
        "manage_feature_request",
        "add_expense",
        "log_expenses_bulk",
        "update_expense",
        "delete_expense",
        "list_expenses",
        "get_daily_snapshot",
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
        assert name in remote_names, f"{name} missing from remote MCP"
        assert hasattr(server, name), f"{name} missing from local MCP"


def test_local_mcp_expense_batch_and_refund_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        if method == "GET" and path == "/expenses":
            return [
                {"id": "e1", "category": "Shopping", "amount_gbp": 100.0, "is_joint": True},
                {"id": "e2", "category": "Shopping", "amount_gbp": -25.0, "is_joint": True},
                {"id": "e3", "category": "Health", "amount_gbp": -10.0, "is_joint": False},
            ]
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    # 1. add_expense with refund flags
    server.add_expense(
        merchant="Zara",
        amount=40.0,
        category="Shopping",
        is_refund=True,
        entry_type="credit",
    )
    assert calls[-1] == (
        "POST",
        "/expenses",
        {
            "merchant": "Zara",
            "amount": 40.0,
            "category": "Shopping",
            "currency": "GBP",
            "is_joint": True,
            "is_refund": True,
            "entry_type": "credit",
        },
    )

    # 2. log_expenses_bulk forwards refund/credit fields
    server.log_expenses_bulk(
        [
            {"merchant": "Shop A", "amount": -15.0, "date": "2026-12-01"},
            {"merchant": "Shop B", "amount": 20.0, "date": "2026-12-01", "entry_type": "refund"},
        ]
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/expenses/commit"
    bulk_items = calls[-1][2]["items"]  # type: ignore[index]
    assert bulk_items[0]["amount"] == -15.0
    assert bulk_items[1]["entry_type"] == "refund"

    # 3. update_expense single vs batch
    server.update_expense(expense_id="exp_1", category="Dining", is_refund=True)
    assert calls[-1] == (
        "PATCH",
        "/expenses/exp_1",
        {"save_rule": False, "category": "Dining", "is_refund": True},
    )

    server.update_expense(
        items=[
            {"expense_id": "exp_1", "category": "Travel"},
            {"expense_id": "exp_2", "is_joint": False},
        ]
    )
    assert calls[-1] == (
        "PATCH",
        "/expenses/batch",
        {
            "items": [
                {"expense_id": "exp_1", "category": "Travel"},
                {"expense_id": "exp_2", "is_joint": False},
            ]
        },
    )

    with pytest.raises(ValueError, match="1 to 50"):
        server.update_expense(items=[])
    with pytest.raises(ValueError, match="Provide expense_id"):
        server.update_expense()

    # 4. delete_expense single vs batch
    server.delete_expense(expense_id="exp_1")
    assert calls[-1] == ("POST", "/expenses/delete", {"expense_id": "exp_1"})

    server.delete_expense(expense_ids=["exp_1", "exp_2"])
    assert calls[-1] == ("POST", "/expenses/delete", {"expense_ids": ["exp_1", "exp_2"]})

    with pytest.raises(ValueError, match="expense_ids"):
        server.delete_expense(expense_ids=[])
    with pytest.raises(ValueError, match="1 to 50"):
        server.delete_expense(expense_ids=[f"e{i}" for i in range(51)])
    with pytest.raises(ValueError, match="Provide expense_id"):
        server.delete_expense()

    # 5. list_expenses net, gross, refunds, and category totals
    summary = server.list_expenses(month="2026-12")
    assert summary["count"] == 3
    assert summary["gross_spend_gbp"] == 100.0
    assert summary["refunds_gbp"] == 35.0
    assert summary["total_gbp"] == 65.0
    assert summary["joint_gbp"] == 75.0
    assert summary["by_category_gbp"]["Shopping"] == 75.0
    assert summary["by_category_gbp"]["Health"] == -10.0


def test_local_mcp_goal_map_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    # 1. get_goal_map
    server.get_goal_map(scope="solo", currency="USD", lens="telemetry")
    assert calls[-1] == (
        "GET",
        "/goal-map",
        {"scope": "solo", "currency": "USD", "lens": "telemetry"},
    )

    # 2. upsert_goal_node single create
    server.upsert_goal_node(
        tier="milestone",
        parent_id="gmn_p1",
        title="£20k ISA",
        binding={"kind": "portfolio", "entity_id": "port_1", "target_value": 20000},
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/goal-map/nodes"
    assert calls[-1][2]["tier"] == "milestone"  # type: ignore[index]
    assert calls[-1][2]["binding"]["kind"] == "portfolio"  # type: ignore[index]

    # 3. upsert_goal_node single patch + clear_binding + URL encoding
    server.upsert_goal_node(id="gmn/a/b", status="completed", clear_binding=True)
    assert calls[-1] == (
        "PATCH",
        "/goal-map/nodes/gmn%2Fa%2Fb",
        {"status": "completed", "binding": None},
    )

    # 4. upsert_goal_node batch + validation
    server.upsert_goal_node(
        nodes=[
            {"id": "c1", "tier": "core", "title": "Vision"},
            {"tier": "pillar", "parent_id": "c1", "title": "Health"},
        ]
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/goal-map/nodes/batch"
    assert len(calls[-1][2]["nodes"]) == 2  # type: ignore[index]

    with pytest.raises(ValueError, match="1 to 25"):
        server.upsert_goal_node(nodes=[])
    with pytest.raises(ValueError, match="1 to 25"):
        server.upsert_goal_node(nodes=[{"tier": "pillar", "title": f"P{i}"} for i in range(26)])
    with pytest.raises(ValueError, match="Provide tier and title"):
        server.upsert_goal_node()

    # 5. delete_goal_node URL encoding + cascade flag + empty validation
    server.delete_goal_node(node_id="gmn_1/2", cascade=True)
    assert calls[-1] == ("DELETE", "/goal-map/nodes/gmn_1%2F2", {"cascade": "true"})

    with pytest.raises(ValueError, match="node_id is required"):
        server.delete_goal_node(node_id="   ")


def test_local_mcp_focus_execution_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    # 1. log_focus_sprint
    server.log_focus_sprint(
        node_id="gmn_leaf1",
        duration_minutes=90,
        planned_minutes=90,
        date="2026-12-15",
        effort_rpe=8,
        friction_note="Pushed through low energy",
        mark_leaf_done=True,
    )
    assert calls[-1] == (
        "POST",
        "/focus/sprints",
        {
            "node_id": "gmn_leaf1",
            "duration_minutes": 90,
            "planned_minutes": 90,
            "status": "completed",
            "friction_note": "Pushed through low energy",
            "mark_leaf_done": True,
            "date": "2026-12-15",
            "effort_rpe": 8,
        },
    )

    with pytest.raises(ValueError, match="node_id is required"):
        server.log_focus_sprint(node_id="  ", duration_minutes=45)
    with pytest.raises(ValueError, match="duration_minutes"):
        server.log_focus_sprint(node_id="gmn_leaf1", duration_minutes=0)

    # 2. get_focus_telemetry clamps days to 90
    server.get_focus_telemetry(days=200, target_date="2026-12-15", scope="household")
    assert calls[-1] == (
        "GET",
        "/focus/telemetry",
        {"days": 90, "scope": "household", "target_date": "2026-12-15"},
    )

    # 3. update_milestone_premortem URL-encodes node_id
    server.update_milestone_premortem(
        node_id="gmn/ms/1",
        likely_failure_point="Skipped Sunday review",
        recovery_rule="Block 20m Monday morning before email",
    )
    assert calls[-1] == (
        "PATCH",
        "/goal-map/nodes/gmn%2Fms%2F1/premortem",
        {
            "likely_failure_point": "Skipped Sunday review",
            "recovery_rule": "Block 20m Monday morning before email",
        },
    )

    with pytest.raises(ValueError, match="node_id is required"):
        server.update_milestone_premortem(
            node_id="   ",
            likely_failure_point="x",
            recovery_rule="y",
        )


def test_local_mcp_hbr_strategy_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    # 1. get_goal_alignment_audit
    server.get_goal_alignment_audit(scope="solo", currency="USD")
    assert calls[-1] == (
        "GET",
        "/goal-map/alignment-audit",
        {"scope": "solo", "currency": "USD"},
    )

    # 2. upsert_goal_node forwards Phase 3 Porter & indicator fields
    server.upsert_goal_node(
        tier="pillar",
        title="Career",
        pillar_state="active",
        demote_pillar_id="gmn_p2",
        override_rationale="Prioritizing promotion track",
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/goal-map/nodes"
    assert calls[-1][2]["pillar_state"] == "active"  # type: ignore[index]
    assert calls[-1][2]["demote_pillar_id"] == "gmn_p2"  # type: ignore[index]

    # 3. resolve_orphan_todo (link, defer, archive + validation)
    server.resolve_orphan_todo(
        brain_item_id="br/1",
        action="link",
        goal_node_id="gmn_p1",
    )
    assert calls[-1] == (
        "POST",
        "/goal-map/orphans/br%2F1/resolve",
        {"action": "link", "defer_days": 7, "goal_node_id": "gmn_p1"},
    )
    server.resolve_orphan_todo(
        brain_item_id="br_2",
        action="defer",
        defer_days=14,
        defer_until="2027-02-01",
    )
    assert calls[-1] == (
        "POST",
        "/goal-map/orphans/br_2/resolve",
        {"action": "defer", "defer_days": 14, "defer_until": "2027-02-01"},
    )
    with pytest.raises(ValueError, match="brain_item_id is required"):
        server.resolve_orphan_todo(brain_item_id="   ", action="archive")
    with pytest.raises(ValueError, match="goal_node_id is required"):
        server.resolve_orphan_todo(brain_item_id="br_1", action="link")

    # 4. generate_executive_review
    server.generate_executive_review(
        quarter="2026-q4",
        scope="solo",
        currency="GBP",
        stagnant_days=45,
        save_to_brain=True,
    )
    assert calls[-1] == (
        "POST",
        "/goal-map/reviews/generate",
        {
            "scope": "solo",
            "currency": "GBP",
            "stagnant_days": 45,
            "save_to_brain": True,
            "quarter": "2026-Q4",
        },
    )


def test_local_mcp_document_hub_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    # 1. docs_search sends mcp_mode=true for server-side sensitivity enforcement
    server.docs_search(
        query="papa sonet",
        owner="Parents",
        category="Vehicles",
        tax_year="2026-27",
        packet="Parents Essentials",
        include_expired=True,
        limit=100,
    )
    assert calls[-1] == (
        "GET",
        "/documents",
        {
            "mcp_mode": "true",
            "include_expired": "true",
            "limit": 50,
            "q": "papa sonet",
            "owner": "Parents",
            "category": "Vehicles",
            "tax_year": "2026-27",
            "packet": "Parents Essentials",
        },
    )

    # 2. docs_get_brief
    server.docs_get_brief(owner="Hardik", packet="ILR 2028 Pack", topic="visa")
    assert calls[-1] == (
        "GET",
        "/documents/brief",
        {
            "include_expired": "false",
            "owner": "Hardik",
            "packet": "ILR 2028 Pack",
            "topic": "visa",
        },
    )

    # 3. docs_expiring
    server.docs_expiring(days=60, owner="Parents")
    assert calls[-1] == (
        "GET",
        "/documents/expiring",
        {"days": 60, "owner": "Parents"},
    )

    # 4. docs_upsert_metadata accepts both list[{key, value}] and dict facts + URL-encodes doc_id
    server.docs_upsert_metadata(
        doc_id="doc/1",
        facts=[{"key": "policy_number", "value": "POL-123"}],
        sensitivity="mcp_masked",
        verified=True,
    )
    assert calls[-1] == (
        "PATCH",
        "/documents/doc%2F1",
        {
            "replace_facts": False,
            "facts": {"policy_number": "POL-123"},
            "sensitivity": "mcp_masked",
            "verified": True,
        },
    )

    with pytest.raises(ValueError, match="doc_id is required"):
        server.docs_upsert_metadata(doc_id="   ", verified=True)

