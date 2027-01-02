"""Unit and integration tests for Goal Mind Map CRUD, hierarchy, scope, and live telemetry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.services import market


def test_goal_map_crud_hierarchy_cycles_and_cascade_delete(client: TestClient) -> None:
    # 1. Batch create a 4-tier tree using temporary ref IDs
    batch_res = client.post(
        "/api/v1/goal-map/nodes/batch",
        json={
            "nodes": [
                {
                    "id": "tmp_core",
                    "tier": "core",
                    "title": "2028 Freedom",
                    "description": "North Star",
                    "visibility": "household",
                },
                {
                    "id": "tmp_pillar",
                    "tier": "pillar",
                    "parent_id": "tmp_core",
                    "title": "Wealth",
                    "visibility": "household",
                },
                {
                    "id": "tmp_ms",
                    "tier": "milestone",
                    "parent_id": "tmp_pillar",
                    "title": "Build Emergency Reserve",
                    "visibility": "household",
                },
                {
                    "tier": "leaf",
                    "parent_id": "tmp_ms",
                    "title": "Automate monthly transfer",
                    "status": "completed",
                    "visibility": "household",
                },
                {
                    "tier": "leaf",
                    "parent_id": "tmp_ms",
                    "title": "Review interest rate",
                    "status": "active",
                    "visibility": "household",
                },
            ]
        },
    )
    assert batch_res.status_code == 200, batch_res.text
    batch_data = batch_res.json()
    assert batch_data["count"] == 5
    core_id = batch_data["id_map"]["tmp_core"]
    pillar_id = batch_data["id_map"]["tmp_pillar"]
    ms_id = batch_data["id_map"]["tmp_ms"]

    # Verify graph read, rollup progress (1/2 leaves = 50% -> amber), and edges
    g = client.get("/api/v1/goal-map?scope=household&currency=GBP&lens=telemetry")
    assert g.status_code == 200
    graph = g.json()
    assert graph["lens"] == "telemetry"
    assert graph["available_lenses"] == ["telemetry", "focus", "alignment"]
    assert graph["summary"]["total_nodes"] == 5
    assert graph["summary"]["completed_leaves"] == 1
    assert graph["summary"]["total_leaves"] == 2
    assert graph["summary"]["pillar_health_counts"]["amber"] == 1
    assert len(graph["edges"]) == 4

    nodes_by_id = {n["id"]: n for n in graph["nodes"]}
    assert nodes_by_id[ms_id]["telemetry"]["progress_pct"] == 50.0
    assert nodes_by_id[ms_id]["health"] == "amber"
    assert nodes_by_id[pillar_id]["telemetry"]["progress_pct"] == 50.0
    assert nodes_by_id[pillar_id]["health"] == "amber"
    assert nodes_by_id[core_id]["telemetry"]["progress_pct"] == 50.0

    # 2. Hierarchy validation errors
    # Core cannot have a parent
    bad_core = client.post(
        "/api/v1/goal-map/nodes",
        json={"tier": "core", "parent_id": pillar_id, "title": "Invalid Core"},
    )
    assert bad_core.status_code == 400

    # Milestone requires a parent (pillar or core)
    bad_ms = client.post(
        "/api/v1/goal-map/nodes",
        json={"tier": "milestone", "title": "Orphan Milestone"},
    )
    assert bad_ms.status_code == 400

    # Leaf cannot attach directly to core
    bad_leaf = client.post(
        "/api/v1/goal-map/nodes",
        json={"tier": "leaf", "parent_id": core_id, "title": "Leaf under Core"},
    )
    assert bad_leaf.status_code == 400

    # Self-parent cycle rejected
    self_cycle = client.patch(
        f"/api/v1/goal-map/nodes/{pillar_id}",
        json={"parent_id": pillar_id},
    )
    assert self_cycle.status_code == 400

    # Changing pillar tier to leaf while it has milestone child is rejected
    bad_retype = client.patch(
        f"/api/v1/goal-map/nodes/{pillar_id}",
        json={"tier": "leaf"},
    )
    assert bad_retype.status_code == 400

    # 3. Non-cascade delete fails with 409 when children exist; cascade=true deletes subtree
    conflict_del = client.delete(f"/api/v1/goal-map/nodes/{pillar_id}")
    assert conflict_del.status_code == 409

    cascade_del = client.delete(f"/api/v1/goal-map/nodes/{pillar_id}?cascade=true")
    assert cascade_del.status_code == 200
    assert cascade_del.json()["deleted_count"] == 4

    after = client.get("/api/v1/goal-map").json()
    assert after["summary"]["total_nodes"] == 1
    assert after["nodes"][0]["id"] == core_id


def test_goal_map_live_telemetry_all_bindings_and_pillar_health(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_gold = lambda _rates=None: {  # noqa: E731
        "gold_24k": {
            "label": "Physical Gold 24K",
            "ticker": "GC=F",
            "purity": 1.0,
            "per_gram_gbp": 100.0,
            "per_gram_usd": 125.0,
            "per_gram_inr": 10000.0,
            "spot_oz_usd": 3888.0,
            "day_change_pct": 0.5,
        }
    }
    monkeypatch.setattr(market, "get_commodity_prices_per_gram", mock_gold)
    monkeypatch.setattr("app.modules.wealth.get_commodity_prices_per_gram", mock_gold)

    today = datetime.now(UTC).date()
    today_iso = today.isoformat()
    yesterday_iso = (today - timedelta(days=1)).isoformat()

    # Seed Accounts (cash + physical gold + liability)
    cash_acc = client.post(
        "/api/v1/accounts",
        json={
            "name": "HSBC Savings",
            "classification": "asset",
            "account_class": "cash",
            "balance": 18000.0,
            "currency": "GBP",
        },
    ).json()
    gold_acc = client.post(
        "/api/v1/accounts",
        json={
            "name": "24K Gold Bars",
            "classification": "asset",
            "account_class": "gold",
            "balance": 0.0,
            "currency": "GBP",
            "commodity_type": "gold_24k",
            "weight_grams": 50.0,
        },
    ).json()
    assert gold_acc["balance"] == 5000.0

    # Seed Portfolio + Holding (conftest mocks get_live_quote -> avg_cost * 1.1)
    port = client.post(
        "/api/v1/portfolios",
        json={"name": "Trading 212 ISA", "broker": "Trading 212"},
    ).json()
    client.post(
        f"/api/v1/portfolios/{port['id']}/holdings",
        json={
            "ticker": "VUAG.L",
            "name": "Vanguard S&P 500",
            "shares": 100,
            "avg_cost": 100.0,
            "currency": "GBP",
            "market": "UK",
        },
    )
    # Mock quote gives 100 * 1.1 = 110 -> 100 shares * 110 GBP = 11,000 GBP

    # Seed Financial Goal linked to cash_acc + port -> 18,000 + 11,000 = 29,000 / 40,000 = 72.5%
    fin_goal = client.post(
        "/api/v1/goals",
        json={
            "title": "Flat Deposit",
            "category": "Housing",
            "target_amount": 40000.0,
            "current_amount": 0.0,
            "currency": "GBP",
            "target_date": "2028-06-01",
            "linked_account_ids": [cash_acc["id"]],
            "linked_portfolio_ids": [port["id"]],
        },
    ).json()

    # Seed Second Brain: pinned vision memory, workouts (2-day streak, 90kg bench PR), todos
    vision_mem = client.post(
        "/api/v1/brain/items",
        json={
            "type": "memory",
            "title": "2028 Life Vision",
            "content": "Achieve calm financial independence and sub-45m 10K.",
            "pinned": True,
            "visibility": "household",
        },
    ).json()
    client.post(
        "/api/v1/brain/items",
        json={
            "type": "workout",
            "title": "Push A",
            "date": yesterday_iso,
            "visibility": "household",
            "metadata": {
                "workout_type": "strength",
                "exercises": [{"name": "Bench Press", "sets": 3, "reps": 5, "weight_kg": 90}],
            },
        },
    )
    client.post(
        "/api/v1/brain/items",
        json={
            "type": "workout",
            "title": "Run",
            "date": today_iso,
            "visibility": "household",
            "metadata": {
                "workout_type": "run",
                "exercises": [{"name": "5K Run", "distance_km": 6.0}],
            },
        },
    )
    todo_done = client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Open ISA",
            "status": "done",
            "tags": ["wealth-ops"],
            "visibility": "household",
        },
    ).json()
    client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Rebalance portfolio",
            "status": "open",
            "tags": ["wealth-ops"],
            "visibility": "household",
        },
    )

    # Create full graph binding every kind
    res = client.post(
        "/api/v1/goal-map/nodes/batch",
        json={
            "nodes": [
                {
                    "id": "c1",
                    "tier": "core",
                    "title": "North Star",
                    "visibility": "household",
                    "binding": {"kind": "brain_memory", "entity_id": vision_mem["id"]},
                },
                {
                    "id": "p_wealth",
                    "tier": "pillar",
                    "parent_id": "c1",
                    "title": "Wealth",
                    "visibility": "household",
                },
                {
                    "id": "p_health",
                    "tier": "pillar",
                    "parent_id": "c1",
                    "title": "Health",
                    "visibility": "household",
                },
                {
                    "id": "p_red",
                    "tier": "pillar",
                    "parent_id": "c1",
                    "title": "At Risk Pillar",
                    "visibility": "household",
                },
                {
                    "id": "m_goal",
                    "tier": "milestone",
                    "parent_id": "p_wealth",
                    "title": "Deposit Target",
                    "visibility": "household",
                    "binding": {"kind": "financial_goal", "entity_id": fin_goal["id"]},
                },
                {
                    "id": "m_gold",
                    "tier": "milestone",
                    "parent_id": "p_wealth",
                    "title": "Gold Reserve",
                    "visibility": "household",
                    "binding": {
                        "kind": "account",
                        "entity_id": gold_acc["id"],
                        "target_value": 5000.0,
                        "currency": "GBP",
                    },
                },
                {
                    "id": "m_port",
                    "tier": "milestone",
                    "parent_id": "p_wealth",
                    "title": "ISA Target",
                    "visibility": "household",
                    "binding": {
                        "kind": "portfolio",
                        "entity_id": port["id"],
                        "target_value": 20000.0,
                        "currency": "GBP",
                    },
                },
                {
                    "id": "m_nw",
                    "tier": "milestone",
                    "parent_id": "p_wealth",
                    "title": "Net Worth Milestone",
                    "visibility": "household",
                    "binding": {
                        "kind": "net_worth",
                        "target_value": 50000.0,
                        "currency": "GBP",
                    },
                },
                {
                    "id": "m_pr",
                    "tier": "milestone",
                    "parent_id": "p_health",
                    "title": "100kg Bench",
                    "visibility": "household",
                    "binding": {
                        "kind": "workout_pr",
                        "exercise_name": "bench press",
                        "metric": "max_weight_kg",
                        "target_value": 100.0,
                    },
                },
                {
                    "id": "m_streak",
                    "tier": "milestone",
                    "parent_id": "p_health",
                    "title": "4-Day Streak",
                    "visibility": "household",
                    "binding": {
                        "kind": "workout_metric",
                        "metric": "current_streak_days",
                        "target_value": 4.0,
                    },
                },
                {
                    "id": "m_todo_tag",
                    "tier": "milestone",
                    "parent_id": "p_health",
                    "title": "Ops Checklist",
                    "visibility": "household",
                    "binding": {"kind": "brain_todo", "todo_tag": "wealth-ops"},
                },
                {
                    "id": "l_todo",
                    "tier": "leaf",
                    "parent_id": "m_goal",
                    "title": "Open ISA Leaf",
                    "visibility": "household",
                    "binding": {"kind": "brain_todo", "entity_id": todo_done["id"]},
                },
                {
                    "id": "m_missing",
                    "tier": "milestone",
                    "parent_id": "p_red",
                    "title": "Deleted Account Link",
                    "visibility": "household",
                    "binding": {
                        "kind": "account",
                        "entity_id": "acc_does_not_exist",
                        "target_value": 1000.0,
                    },
                },
                {
                    "id": "m_overdue",
                    "tier": "milestone",
                    "parent_id": "p_red",
                    "title": "Past Due Target",
                    "due_date": "2020-01-01",
                    "visibility": "household",
                    "binding": {
                        "kind": "workout_metric",
                        "metric": "workouts_7d",
                        "target_value": 10.0,
                    },
                },
            ]
        },
    )
    assert res.status_code == 200, res.text
    id_map = res.json()["id_map"]

    graph = client.get("/api/v1/goal-map?scope=household&currency=GBP").json()
    by_id = {n["id"]: n for n in graph["nodes"]}

    # Core has vision excerpt AND rolled-up progress
    core = by_id[id_map["c1"]]
    assert core["telemetry"]["resolved"] is True
    assert core["telemetry"]["entity_label"] == "2028 Life Vision"
    assert "financial independence" in core["telemetry"]["vision_excerpt"]
    assert core["telemetry"]["progress_pct"] is not None

    # Financial Goal (18k + 11k = 29k / 40k = 72.5%)
    assert by_id[id_map["m_goal"]]["telemetry"]["progress_pct"] == 72.5
    assert by_id[id_map["m_goal"]]["health"] == "green"

    # Gold Account repriced (50g * £100 = £5000 / £5000 = 100%)
    assert by_id[id_map["m_gold"]]["telemetry"]["current_value"] == 5000.0
    assert by_id[id_map["m_gold"]]["telemetry"]["progress_pct"] == 100.0
    assert by_id[id_map["m_gold"]]["telemetry"]["is_completed"] is True

    # Portfolio (£11,000 / £20,000 = 55%)
    assert by_id[id_map["m_port"]]["telemetry"]["current_value"] == 11000.0
    assert by_id[id_map["m_port"]]["telemetry"]["progress_pct"] == 55.0

    # Net Worth (18k cash + 5k gold + 11k portfolio = 34k / 50k = 68%)
    assert by_id[id_map["m_nw"]]["telemetry"]["current_value"] == 34000.0
    assert by_id[id_map["m_nw"]]["telemetry"]["progress_pct"] == 68.0

    # Wealth pillar avg = (72.5 + 100 + 55 + 68) / 4 = 73.9% -> green!
    assert by_id[id_map["p_wealth"]]["telemetry"]["progress_pct"] == 73.9
    assert by_id[id_map["p_wealth"]]["health"] == "green"

    # Workout PR (90 / 100 kg = 90%) & Streak (2 / 4 days = 50%) & Todo Tag (1 / 2 = 50%)
    assert by_id[id_map["m_pr"]]["telemetry"]["progress_pct"] == 90.0
    assert by_id[id_map["m_streak"]]["telemetry"]["progress_pct"] == 50.0
    assert by_id[id_map["m_todo_tag"]]["telemetry"]["progress_pct"] == 50.0
    # Health pillar avg = (90 + 50 + 50) / 3 = 63.3% -> amber!
    assert by_id[id_map["p_health"]]["telemetry"]["progress_pct"] == 63.3
    assert by_id[id_map["p_health"]]["health"] == "amber"

    # Leaf bound to completed todo -> completed + 100%
    assert by_id[id_map["l_todo"]]["telemetry"]["is_completed"] is True
    assert by_id[id_map["l_todo"]]["telemetry"]["progress_pct"] == 100.0

    # Missing entity degrades cleanly with warning + red health
    assert by_id[id_map["m_missing"]]["telemetry"]["resolved"] is False
    assert "not found" in by_id[id_map["m_missing"]]["telemetry"]["warning"].lower()
    assert by_id[id_map["m_missing"]]["health"] == "red"

    # Overdue milestone -> red, At Risk Pillar -> red
    assert by_id[id_map["m_overdue"]]["health"] == "red"
    assert by_id[id_map["p_red"]]["health"] == "red"
    assert graph["summary"]["pillar_health_counts"] == {
        "green": 1,
        "amber": 1,
        "red": 1,
        "neutral": 0,
    }


def test_goal_map_solo_household_isolation_and_lazy_quotes(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_a = {"x-dev-user-id": "user-a", "x-dev-user-email": "hardik@arca.dev"}
    user_b = {"x-dev-user-id": "user-b", "x-dev-user-email": "saumya@arca.dev"}

    invite = client.post("/api/v1/household/invite", headers=user_a).json()
    assert (
        client.post(
            "/api/v1/household/join",
            json={"invite_code": invite["invite_code"]},
            headers=user_b,
        ).status_code
        == 200
    )

    # Create a solo node and a household node as user A
    solo_node = client.post(
        "/api/v1/goal-map/nodes",
        headers=user_a,
        json={"tier": "pillar", "title": "Private Craft", "visibility": "solo"},
    ).json()
    shared_node = client.post(
        "/api/v1/goal-map/nodes",
        headers=user_a,
        json={"tier": "pillar", "title": "Household Home", "visibility": "household"},
    ).json()
    # Attach a solo milestone under the household pillar as user A
    solo_child = client.post(
        "/api/v1/goal-map/nodes",
        headers=user_a,
        json={
            "tier": "milestone",
            "parent_id": shared_node["id"],
            "title": "Secret Milestone",
            "visibility": "solo",
        },
    ).json()

    # Ensure live market quotes are NOT called when no portfolio/net_worth bindings exist
    def fail_if_quoted(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise AssertionError("get_live_quote should not be called without portfolio bindings")

    monkeypatch.setattr(market, "get_live_quote", fail_if_quoted)

    # User B sees only shared_node in household scope, never user A's solo nodes
    b_hh = client.get("/api/v1/goal-map?scope=household", headers=user_b).json()
    b_ids = {n["id"] for n in b_hh["nodes"]}
    assert shared_node["id"] in b_ids
    assert solo_node["id"] not in b_ids
    assert solo_child["id"] not in b_ids

    # User B in solo scope sees neither of user A's nodes
    b_solo = client.get("/api/v1/goal-map?scope=solo", headers=user_b).json()
    assert b_solo["nodes"] == []

    # User B cannot patch or delete user A's solo node
    assert (
        client.patch(
            f"/api/v1/goal-map/nodes/{solo_node['id']}",
            headers=user_b,
            json={"title": "Hacked"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/goal-map/nodes/{solo_node['id']}",
            headers=user_b,
        ).status_code
        == 404
    )

    # User B cannot cascade-delete shared_node because it contains user A's solo child
    assert (
        client.delete(
            f"/api/v1/goal-map/nodes/{shared_node['id']}?cascade=true",
            headers=user_b,
        ).status_code
        == 409
    )
