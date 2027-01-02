"""Unit & integration tests for Goal Mind Map Phase 2: Huberman Neuroscience & Focus Execution."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.modules.focus import evaluate_dopamine_reinforcement


def _seed_graph(client: TestClient, headers: dict[str, str] | None = None) -> dict[str, str]:
    """Seed a core -> pillar -> milestone -> 2 leaves graph and return ID map."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    res = client.post(
        "/api/v1/goal-map/nodes/batch",
        headers=headers or {},
        json={
            "nodes": [
                {"id": "c1", "tier": "core", "title": "2028 Peak Craft", "visibility": "solo"},
                {
                    "id": "p1",
                    "tier": "pillar",
                    "parent_id": "c1",
                    "title": "Craft",
                    "visibility": "solo",
                },
                {
                    "id": "m1",
                    "tier": "milestone",
                    "parent_id": "p1",
                    "title": "Ship Focus Engine",
                    "visibility": "solo",
                    "likely_failure_point": "Afternoon context-switching into Slack & email",
                    "recovery_rule": (
                        "Close browser tabs, 2-min physiological sigh, resume 25m sprint"
                    ),
                },
                {
                    "id": "l1",
                    "tier": "leaf",
                    "parent_id": "m1",
                    "title": "Implement Ultradian Load Analyzer",
                    "visibility": "solo",
                    "friction_level": "high",
                    "scheduled_date": today,
                    "estimated_sprints": 1,
                },
                {
                    "id": "l2",
                    "tier": "leaf",
                    "parent_id": "m1",
                    "title": "Write Focus Execution UI",
                    "visibility": "solo",
                    "friction_level": "high",
                    "scheduled_date": today,
                    "estimated_sprints": 1,
                },
            ]
        },
    )
    assert res.status_code == 200, res.text
    return res.json()["id_map"]


def test_milestone_premortem_persistence_and_validation(client: TestClient) -> None:
    ids = _seed_graph(client)

    # Pre-mortem fields created via batch appear in GET /api/v1/goal-map
    graph = client.get("/api/v1/goal-map?scope=solo").json()
    by_id = {n["id"]: n for n in graph["nodes"]}
    ms = by_id[ids["m1"]]
    assert ms["likely_failure_point"] == "Afternoon context-switching into Slack & email"
    assert "physiological sigh" in ms["recovery_rule"]

    # Dedicated PATCH /premortem updates milestone pre-mortem idempotently
    patch_res = client.patch(
        f"/api/v1/goal-map/nodes/{ids['m1']}/premortem",
        json={
            "likely_failure_point": "Late night scrolling reduces morning alertness",
            "recovery_rule": "Phone outside bedroom by 10pm + 10m morning sunlight",
        },
    )
    assert patch_res.status_code == 200, patch_res.text
    updated = patch_res.json()
    assert updated["likely_failure_point"] == "Late night scrolling reduces morning alertness"
    assert updated["recovery_rule"] == "Phone outside bedroom by 10pm + 10m morning sunlight"

    # Rejects non-milestone nodes (leaf & pillar) with 400
    bad_leaf = client.patch(
        f"/api/v1/goal-map/nodes/{ids['l1']}/premortem",
        json={"likely_failure_point": "x", "recovery_rule": "y"},
    )
    assert bad_leaf.status_code == 400

    bad_pillar = client.patch(
        f"/api/v1/goal-map/nodes/{ids['p1']}/premortem",
        json={"likely_failure_point": "x", "recovery_rule": "y"},
    )
    assert bad_pillar.status_code == 400

    # Missing node returns 404
    missing = client.patch(
        "/api/v1/goal-map/nodes/gmn_missing/premortem",
        json={"likely_failure_point": "x", "recovery_rule": "y"},
    )
    assert missing.status_code == 404


def test_dopamine_rpe_reinforcement_is_intermittent_and_deterministic() -> None:
    # Aborted sprints never trigger reinforcement
    aborted = evaluate_dopamine_reinforcement(
        sprint_id="fsp_aborted_1",
        status="aborted",
        effort_rpe=9,
        friction_note="Stopped early",
        milestone_completed=True,
    )
    assert aborted["triggered"] is False
    assert aborted["message"] is None

    # Deterministic for the same sprint_id
    first = evaluate_dopamine_reinforcement(
        sprint_id="fsp_det_check",
        status="completed",
        effort_rpe=8,
        friction_note="Pushed through fatigue",
        milestone_completed=False,
    )
    second = evaluate_dopamine_reinforcement(
        sprint_id="fsp_det_check",
        status="completed",
        effort_rpe=8,
        friction_note="Pushed through fatigue",
        milestone_completed=False,
    )
    assert first == second

    # Variable-ratio intermittency across 40 sprints: neither 0% nor 100% static confetti
    base_hits = 0
    high_rpe_hits = 0
    milestone_hits = 0
    for i in range(40):
        sid = f"fsp_sample_{i:03d}"
        if evaluate_dopamine_reinforcement(
            sprint_id=sid,
            status="completed",
            effort_rpe=4,
            friction_note="",
            milestone_completed=False,
        )["triggered"]:
            base_hits += 1
        if evaluate_dopamine_reinforcement(
            sprint_id=sid,
            status="completed",
            effort_rpe=9,
            friction_note="Overcame resistance",
            milestone_completed=False,
        )["triggered"]:
            high_rpe_hits += 1
        if evaluate_dopamine_reinforcement(
            sprint_id=sid,
            status="completed",
            effort_rpe=7,
            friction_note="Finished final leaf",
            milestone_completed=True,
        )["triggered"]:
            milestone_hits += 1

    assert 1 <= base_hits < 40, f"Expected intermittent base triggers, got {base_hits}/40"
    assert high_rpe_hits >= base_hits
    assert milestone_hits >= high_rpe_hits
    assert milestone_hits < 40, "Even milestone triggers remain intermittent, never static 100%"


def test_focus_sprint_persistence_ultradian_overload_and_telemetry(client: TestClient) -> None:
    ids = _seed_graph(client)
    target_day = "2026-12-15"

    # Create a 3rd high-friction leaf scheduled on target_day
    l3 = client.post(
        "/api/v1/goal-map/nodes",
        json={
            "tier": "leaf",
            "parent_id": ids["m1"],
            "title": "Design Telemetry Charts",
            "friction_level": "high",
            "scheduled_date": target_day,
            "estimated_sprints": 1,
        },
    ).json()

    # Also schedule l1 & l2 on target_day
    client.patch(f"/api/v1/goal-map/nodes/{ids['l1']}", json={"scheduled_date": target_day})
    client.patch(f"/api/v1/goal-map/nodes/{ids['l2']}", json={"scheduled_date": target_day})

    # Initially 3 scheduled high-friction leaves on target_day -> caution
    t1 = client.get(f"/api/v1/focus/telemetry?days=14&target_date={target_day}&scope=solo")
    assert t1.status_code == 200, t1.text
    tel1 = t1.json()
    assert tel1["target_day_load"]["scheduled_high_friction_leaves"] == 3
    assert tel1["target_day_load"]["deep_cognitive_bouts"] == 3
    assert tel1["target_day_load"]["load_status"] == "caution"
    assert tel1["recovery_nudge"] is not None

    # Log a sprint on l1 and mark leaf done -> should NOT double count (still 3 bouts total!)
    sp1 = client.post(
        "/api/v1/focus/sprints",
        json={
            "node_id": ids["l1"],
            "duration_minutes": 90,
            "planned_minutes": 90,
            "date": target_day,
            "completed_at": f"{target_day}T10:30:00+00:00",
            "effort_rpe": 8,
            "friction_note": "Low energy after poor sleep, pushed through first 15m wall",
            "mark_leaf_done": True,
        },
    )
    assert sp1.status_code == 200, sp1.text
    sp1_data = sp1.json()
    assert sp1_data["sprint"]["duration_minutes"] == 90
    assert sp1_data["sprint"]["effort_rpe"] == 8
    assert sp1_data["leaf_node"]["status"] == "completed"
    assert sp1_data["daily_load"]["completed_sprints"] == 1
    assert sp1_data["daily_load"]["remaining_scheduled_bouts"] == 2
    assert sp1_data["daily_load"]["deep_cognitive_bouts"] == 3
    assert sp1_data["daily_load"]["load_status"] == "caution"

    # Log a Second Brain workout on the SAME day -> 3 deep bouts + 1 workout => OVERLOADED!
    wk = client.post(
        "/api/v1/brain/items",
        json={
            "type": "workout",
            "title": "Heavy Deadlifts & Conditioning",
            "date": target_day,
            "visibility": "solo",
        },
    )
    assert wk.status_code == 200

    # Log a 2nd sprint (aborted) on l2 to test completion rate & friction logs
    sp2 = client.post(
        "/api/v1/focus/sprints",
        json={
            "node_id": ids["l2"],
            "duration_minutes": 35,
            "planned_minutes": 90,
            "date": target_day,
            "completed_at": f"{target_day}T14:00:00+00:00",
            "status": "aborted",
            "effort_rpe": 9,
            "friction_note": "Mental fatigue hit hard; stopped for NSDR",
        },
    )
    assert sp2.status_code == 200
    assert sp2.json()["reinforcement"]["triggered"] is False

    # Check telemetry now shows overloaded + workout count + peak hours + friction logs
    t2 = client.get(f"/api/v1/focus/telemetry?days=14&target_date={target_day}&scope=solo").json()
    assert t2["target_day_load"]["brain_workouts"] == 1
    assert t2["target_day_load"]["deep_cognitive_bouts"] == 3
    assert t2["target_day_load"]["total_load_bouts"] == 4
    assert t2["target_day_load"]["load_status"] == "overloaded"
    assert "NSDR" in t2["target_day_load"]["nudge"]
    assert len(t2["overloaded_days"]) >= 1
    assert t2["summary"]["total_sprints"] == 2
    assert t2["summary"]["completed_sprints"] == 1
    assert t2["summary"]["aborted_sprints"] == 1
    assert t2["summary"]["completion_rate_pct"] == 50.0
    assert t2["summary"]["total_focus_minutes"] == 125
    assert t2["summary"]["avg_effort_rpe"] == 8.5
    assert t2["peak_hours"][0]["hour"] == 10
    assert len(t2["friction_logs"]) == 2

    # List sprints filtered by node_id and date
    list_res = client.get(f"/api/v1/focus/sprints?date={target_day}&node_id={ids['l1']}&scope=solo")
    assert list_res.status_code == 200
    assert list_res.json()["count"] == 1
    assert list_res.json()["items"][0]["node_id"] == ids["l1"]

    # Missing node returns 404, invalid RPE returns 422, invalid target_date returns 400
    assert (
        client.post(
            "/api/v1/focus/sprints",
            json={"node_id": "gmn_nope", "duration_minutes": 45},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/focus/sprints",
            json={"node_id": l3["id"], "duration_minutes": 45, "effort_rpe": 15},
        ).status_code
        == 422
    )
    assert client.get("/api/v1/focus/telemetry?target_date=bad-date").status_code == 400


def test_focus_solo_household_security_isolation(client: TestClient) -> None:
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

    ids_a = _seed_graph(client, headers=user_a)
    today = datetime.now(UTC).strftime("%Y-%m-%d")

    # User A logs a solo sprint
    sp_a = client.post(
        "/api/v1/focus/sprints",
        headers=user_a,
        json={
            "node_id": ids_a["l1"],
            "duration_minutes": 60,
            "date": today,
            "effort_rpe": 7,
            "friction_note": "Private solo focus note",
        },
    )
    assert sp_a.status_code == 200

    # User B cannot update User A's solo pre-mortem or log a sprint against User A's solo leaf
    assert (
        client.patch(
            f"/api/v1/goal-map/nodes/{ids_a['m1']}/premortem",
            headers=user_b,
            json={"likely_failure_point": "hack", "recovery_rule": "hack"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/focus/sprints",
            headers=user_b,
            json={"node_id": ids_a["l1"], "duration_minutes": 45},
        ).status_code
        == 404
    )

    # User B's sprint list and telemetry (even in household scope) do not leak User A's solo data
    b_sprints = client.get("/api/v1/focus/sprints?scope=household", headers=user_b).json()
    assert b_sprints["count"] == 0

    b_tel = client.get(
        f"/api/v1/focus/telemetry?target_date={today}&scope=household", headers=user_b
    ).json()
    assert b_tel["summary"]["total_sprints"] == 0
    assert b_tel["target_day_load"]["scheduled_high_friction_leaves"] == 0
    assert b_tel["friction_logs"] == []
