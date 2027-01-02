"""Unit & API tests for Goal Mind Map Phase 3: HBR Strategy, Alignment Lens & Executive Reviews."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.deps import AuthContext, get_auth_context
from app.jobs import scheduler


def _seed_three_pillars(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/v1/goal-map/nodes/batch",
        json={
            "nodes": [
                {"id": "c", "tier": "core", "title": "2028 North Star", "visibility": "solo"},
                {
                    "id": "p1",
                    "tier": "pillar",
                    "parent_id": "c",
                    "title": "Wealth",
                    "pillar_state": "active",
                    "visibility": "solo",
                },
                {
                    "id": "p2",
                    "tier": "pillar",
                    "parent_id": "c",
                    "title": "Health",
                    "pillar_state": "active",
                    "visibility": "solo",
                },
                {
                    "id": "p3",
                    "tier": "pillar",
                    "parent_id": "c",
                    "title": "Craft",
                    "pillar_state": "active",
                    "visibility": "solo",
                },
            ]
        },
    )
    assert res.status_code == 200, res.text
    return res.json()["id_map"]


def test_porter_tradeoff_gate_swap_and_override(client: TestClient) -> None:
    ids = _seed_three_pillars(client)

    # Editing an already-active pillar succeeds without triggering the trade-off gate
    rename = client.patch(
        f"/api/v1/goal-map/nodes/{ids['p1']}",
        json={"title": "Wealth & Investing"},
    )
    assert rename.status_code == 200
    assert rename.json()["pillar_state"] == "active"

    # Attempting to add a 4th active Primary Branch returns HTTP 409 TRADE_OFF_GATE_REQUIRED
    blocked = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "pillar",
            "parent_id": ids["c"],
            "title": "Relationships",
            "pillar_state": "active",
        },
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "TRADE_OFF_GATE_REQUIRED"
    assert "Capacity is fixed" in detail["message"]
    assert detail["active_pillar_cap"] == 3
    assert detail["active_pillar_count"] == 3
    assert len(detail["active_pillars"]) == 3

    # Creating a 4th pillar directly in maintenance mode succeeds cleanly
    maint = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "pillar",
            "parent_id": ids["c"],
            "title": "Side Venture",
            "pillar_state": "maintenance",
        },
    )
    assert maint.status_code == 200
    maint_id = maint.json()["id"]
    assert maint.json()["pillar_state"] == "maintenance"

    # Activating that maintenance pillar without swap/override hits 409
    activate_blocked = client.patch(
        f"/api/v1/goal-map/nodes/{maint_id}",
        json={"pillar_state": "active"},
    )
    assert activate_blocked.status_code == 409
    assert activate_blocked.json()["detail"]["code"] == "TRADE_OFF_GATE_REQUIRED"

    # Invalid demote_pillar_id returns 400
    bad_demote = client.patch(
        f"/api/v1/goal-map/nodes/{maint_id}",
        json={"pillar_state": "active", "demote_pillar_id": "gmn_missing"},
    )
    assert bad_demote.status_code == 400

    # Swapping an existing active pillar to maintenance succeeds & logs trade-off audit
    swapped = client.patch(
        f"/api/v1/goal-map/nodes/{maint_id}",
        json={"pillar_state": "active", "demote_pillar_id": ids["p3"]},
    )
    assert swapped.status_code == 200
    assert swapped.json()["pillar_state"] == "active"

    audit = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    ba = audit["branch_allocation"]
    assert ba["active_count"] == 3
    assert ba["maintenance_count"] == 1
    assert ba["over_cap"] is False
    assert ba["maintenance_pillars"][0]["id"] == ids["p3"]
    assert audit["trade_off_history"][0]["action"] == "swap_to_maintenance"
    assert audit["trade_off_history"][0]["demoted_pillar_id"] == ids["p3"]

    # Explicit override with rationale activates a 4th branch & flags over_cap
    overridden = client.patch(
        f"/api/v1/goal-map/nodes/{ids['p3']}",
        json={
            "pillar_state": "active",
            "override_rationale": (
                "Time-boxed 30-day Q2 launch sprint before returning to 3 pillars."
            ),
        },
    )
    assert overridden.status_code == 200
    assert overridden.json()["pillar_state"] == "active"

    audit2 = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    assert audit2["branch_allocation"]["active_count"] == 4
    assert audit2["branch_allocation"]["over_cap"] is True
    assert any("exceed Porter" in w for w in audit2["branch_allocation"]["capacity_warnings"])
    assert audit2["trade_off_history"][0]["action"] == "explicit_override"


def test_leading_vs_lagging_indicator_audit_and_overallocation(client: TestClient) -> None:
    ids = _seed_three_pillars(client)

    # Create 5 active milestones under Wealth (triggers over-allocation > 4)
    ms_ids: list[str] = []
    for idx in range(5):
        r = client.post(
            "/api/v1/goal-map/nodes",
            json={
                "tier": "milestone",
                "parent_id": ids["p1"],
                "title": f"Lagging Wealth Target {idx + 1}",
                "indicator_type": "lagging",
            },
        )
        assert r.status_code == 200
        ms_ids.append(r.json()["id"])

    # Create 1 leading milestone under Health (should NOT be flagged as unwired lagging)
    lead_ms = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "milestone",
            "parent_id": ids["p2"],
            "title": "4 Workouts / Week",
            "indicator_type": "leading",
        },
    )
    assert lead_ms.status_code == 200

    audit = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    ia = audit["indicator_audit"]
    assert ia["unwired_lagging_count"] == 5
    assert ia["wired_lagging_count"] == 0
    assert ia["leading_milestone_count"] == 1
    assert len(audit["branch_allocation"]["overallocated_pillars"]) == 1
    assert audit["branch_allocation"]["overallocated_pillars"][0]["id"] == ids["p1"]

    # Add a paused leaf to milestone 0 -> paused leaves do NOT satisfy active leading wiring
    paused_leaf = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "leaf",
            "parent_id": ms_ids[0],
            "title": "Paused SIP Draft",
            "status": "paused",
            "indicator_type": "leading",
        },
    )
    assert paused_leaf.status_code == 200
    audit_still = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    assert audit_still["indicator_audit"]["unwired_lagging_count"] == 5

    # Activate that leaf -> milestone 0 becomes wired and leaves unwired list
    client.patch(f"/api/v1/goal-map/nodes/{paused_leaf.json()['id']}", json={"status": "active"})
    audit_after = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    assert audit_after["indicator_audit"]["wired_lagging_count"] == 1
    assert audit_after["indicator_audit"]["unwired_lagging_count"] == 4
    unwired_ids = {m["id"] for m in audit_after["indicator_audit"]["unwired_lagging_milestones"]}
    assert ms_ids[0] not in unwired_ids


def test_orphan_work_detection_resolution_and_weekly_sweep(client: TestClient) -> None:
    ids = _seed_three_pillars(client)

    # Create 3 open todos: 1 bound via brain_todo leaf, 2 unlinked orphans
    t_linked = client.post(
        "/api/v1/brain/items",
        json={"type": "todo", "title": "Review ISA statement", "visibility": "solo"},
    ).json()
    t_orphan1 = client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Clean random inbox newsletters",
            "date": "2026-10-01",
            "visibility": "solo",
        },
    ).json()
    t_orphan2 = client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Buy spare desk lamp",
            "date": "2026-12-01",
            "visibility": "solo",
        },
    ).json()

    # Bind t_linked to a leaf under Wealth
    client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "leaf",
            "parent_id": ids["p1"],
            "title": "Check ISA",
            "binding": {"kind": "brain_todo", "entity_id": t_linked["id"]},
        },
    )

    audit = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    ow = audit["orphan_work"]
    assert ow["open_todos_count"] == 3
    assert ow["linked_todos_count"] == 1
    assert ow["orphan_count"] == 2
    orphan_ids = {t["id"] for t in ow["orphan_todos"]}
    assert orphan_ids == {t_orphan1["id"], t_orphan2["id"]}

    # Run weekly_orphan_sweep automation via API & scheduler
    auto_run = client.post("/api/v1/automations/weekly_orphan_sweep/run")
    assert auto_run.status_code == 200
    assert auto_run.json()["result"]["orphan_count"] == 2

    sched_res = scheduler.handler({"job": "weekly_orphan_sweep"})
    assert sched_res["status"] == "ok"
    assert sched_res["job"] == "weekly_orphan_sweep"

    # Defer t_orphan1 (+7d) -> increments deferral_count
    def_res = client.post(
        f"/api/v1/goal-map/orphans/{t_orphan1['id']}/resolve",
        json={"action": "defer", "defer_days": 7},
    )
    assert def_res.status_code == 200
    assert def_res.json()["item"]["metadata"]["deferral_count"] == 1

    # Link t_orphan1 to Wealth pillar -> no longer an orphan
    link_res = client.post(
        f"/api/v1/goal-map/orphans/{t_orphan1['id']}/resolve",
        json={"action": "link", "goal_node_id": ids["p1"]},
    )
    assert link_res.status_code == 200
    assert link_res.json()["item"]["metadata"]["goal_node_id"] == ids["p1"]

    # Archive t_orphan2 -> zero orphans left!
    arch_res = client.post(
        f"/api/v1/goal-map/orphans/{t_orphan2['id']}/resolve",
        json={"action": "archive"},
    )
    assert arch_res.status_code == 200
    assert arch_res.json()["item"]["status"] == "archived"

    audit_clean = client.get("/api/v1/goal-map/alignment-audit?scope=solo").json()
    assert audit_clean["orphan_work"]["orphan_count"] == 0
    assert audit_clean["orphan_work"]["linked_todos_count"] == 2
    assert audit_clean["orphan_work"]["latest_weekly_sweep"] is not None


def test_quarterly_double_loop_executive_review_and_brain_save(client: TestClient) -> None:
    ids = _seed_three_pillars(client)

    # Create a lagging milestone with no leading leaf and defer its due_date twice
    ms = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "milestone",
            "parent_id": ids["p1"],
            "title": "Build £50k Tax-Free Buffer",
            "indicator_type": "lagging",
            "due_date": "2026-06-01",
        },
    ).json()
    client.patch(f"/api/v1/goal-map/nodes/{ms['id']}", json={"due_date": "2026-09-01"})
    ms_deferred = client.patch(
        f"/api/v1/goal-map/nodes/{ms['id']}", json={"due_date": "2026-12-01"}
    ).json()
    assert ms_deferred["deferral_count"] == 2

    # Create a repeatedly deferred orphan todo
    todo = client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Re-evaluate unused software subscriptions",
            "date": "2026-01-10",
            "visibility": "solo",
        },
    ).json()
    client.post(f"/api/v1/goal-map/orphans/{todo['id']}/resolve", json={"action": "defer"})
    client.post(f"/api/v1/goal-map/orphans/{todo['id']}/resolve", json={"action": "defer"})

    # Generate Q4 review and persist to Second Brain
    rev_res = client.post(
        "/api/v1/goal-map/reviews/generate",
        json={
            "quarter": "2026-Q4",
            "scope": "solo",
            "save_to_brain": True,
        },
    )
    assert rev_res.status_code == 200, rev_res.text
    review = rev_res.json()
    assert review["quarter"] == "2026-Q4"
    assert review["brain_item_id"] is not None
    assert review["metrics"]["unwired_lagging_count"] == 1
    assert review["metrics"]["flagged_milestones_count"] >= 1
    assert review["metrics"]["flagged_todos_count"] >= 1
    assert any("Build £50k Tax-Free Buffer" in m["title"] for m in review["flagged_milestones"])
    assert any("still the right target" in q for q in review["double_loop_questions"])
    assert "# 2026-Q4 Quarterly Double-Loop Executive Review" in review["markdown_memo"]

    # Saved review appears in GET /goal-map/reviews and in Second Brain notes
    listed = client.get("/api/v1/goal-map/reviews?scope=solo").json()
    assert listed["count"] == 1
    assert listed["items"][0]["id"] == review["id"]

    brain_notes = client.get(
        "/api/v1/brain/items?type=note&tags=executive-review&scope=solo"
    ).json()
    assert brain_notes["count"] == 1
    assert brain_notes["items"][0]["id"] == review["brain_item_id"]


def test_goal_strategy_solo_scope_isolation(client: TestClient) -> None:
    app = client.app
    user_a = AuthContext(
        user_id="user-a",
        email="a@example.com",
        name="User A",
        household_id="hh-iso",
        default_currency="GBP",
    )
    user_b = AuthContext(
        user_id="user-b",
        email="b@example.com",
        name="User B",
        household_id="hh-iso",
        default_currency="GBP",
    )

    # User A creates solo pillar, solo unwired lagging milestone, solo orphan todo, and solo review
    app.dependency_overrides[get_auth_context] = lambda: user_a
    p = client.post(
        "/api/v1/goal-map/nodes",
        json={"tier": "pillar", "title": "A Solo Pillar", "visibility": "solo"},
    ).json()
    client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "milestone",
            "parent_id": p["id"],
            "title": "A Secret Lagging Goal",
            "visibility": "solo",
        },
    )
    solo_todo = client.post(
        "/api/v1/brain/items",
        json={"type": "todo", "title": "A Private Todo", "visibility": "solo"},
    ).json()
    client.post(
        "/api/v1/goal-map/reviews/generate",
        json={"quarter": "2026-Q4", "scope": "solo"},
    )

    # Switch to User B -> cannot see A's solo items or resolve A's solo todo
    app.dependency_overrides[get_auth_context] = lambda: user_b
    b_audit = client.get("/api/v1/goal-map/alignment-audit?scope=household").json()
    assert b_audit["indicator_audit"]["unwired_lagging_count"] == 0
    assert b_audit["orphan_work"]["orphan_count"] == 0

    b_reviews = client.get("/api/v1/goal-map/reviews?scope=household").json()
    assert b_reviews["count"] == 0

    b_resolve = client.post(
        f"/api/v1/goal-map/orphans/{solo_todo['id']}/resolve",
        json={"action": "archive"},
    )
    assert b_resolve.status_code == 404
