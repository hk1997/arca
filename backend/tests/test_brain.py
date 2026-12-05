"""Tests for the unified Second Brain API and its 4 generic MCP tools."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient


def test_brain_crud_privacy_search_and_workout_stats(client: TestClient) -> None:
    user_a = {"x-dev-user-id": "user-a", "x-dev-user-email": "hardik@arca.dev"}
    user_b = {"x-dev-user-id": "user-b", "x-dev-user-email": "saumya@arca.dev"}

    # Link both users into one household
    invite = client.post("/api/v1/household/invite", headers=user_a).json()
    join = client.post(
        "/api/v1/household/join",
        json={"invite_code": invite["invite_code"]},
        headers=user_b,
    )
    assert join.status_code == 200

    today = datetime.now(UTC).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    today_iso = today.isoformat()

    # 1. Create a pinned solo memory with semantic search_keywords
    mem = client.post(
        "/api/v1/brain/items",
        headers=user_a,
        json={
            "type": "memory",
            "title": "UK Passport Expiry",
            "content": "Passport expires November 2031; renew 6 months prior.",
            "pinned": True,
            "tags": ["admin", "travel"],
            "search_keywords": ["documents", "id", "flight", "visa", "renewal"],
            "visibility": "solo",
        },
    )
    assert mem.status_code == 200
    mem_id = mem.json()["id"]

    # Create a shared household todo
    todo = client.post(
        "/api/v1/brain/items",
        headers=user_a,
        json={
            "type": "todo",
            "title": "Check-in EasyJet Winter Trip",
            "content": "Seats together near front",
            "date": today_iso,
            "tags": ["winter-trip"],
            "visibility": "household",
            "metadata": {"priority": "high"},
        },
    )
    assert todo.status_code == 200
    todo_data = todo.json()
    assert todo_data["status"] == "open"
    assert todo_data["metadata"]["priority"] == "high"

    # Privacy isolation: Partner (user_b) sees household todo, NEVER user_a's solo memory
    b_brief = client.get("/api/v1/brain/briefing", headers=user_b).json()
    assert len(b_brief["pinned_memories"]) == 0
    assert len(b_brief["open_todos"]) == 1
    assert b_brief["open_todos"][0]["id"] == todo_data["id"]

    # Partner cannot patch or delete user_a's solo memory
    assert client.patch(
        f"/api/v1/brain/items/{mem_id}",
        headers=user_b,
        json={"pinned": False},
    ).status_code == 404
    assert client.delete(f"/api/v1/brain/items/{mem_id}", headers=user_b).status_code == 404

    # 2. Log two consecutive solo workouts with slightly varied LLM metadata keys
    w1 = client.post(
        "/api/v1/brain/items",
        headers=user_a,
        json={
            "type": "workout",
            "title": "Push Day",
            "date": yesterday,
            "tags": ["gym", "push"],
            "visibility": "solo",
            "metadata": {
                "workout_type": "strength",
                "duration": "45 min",
                "rpe": 8,
                "lifts": [
                    {"exercise": "Bench Press", "sets": 3, "reps": 8, "weight": "70 kg"},
                    {"name": "Incline DB Press", "sets": 3, "reps": 10, "weight_kg": 22.5},
                ],
            },
        },
    )
    assert w1.status_code == 200
    w1_meta = w1.json()["metadata"]
    assert w1_meta["duration_min"] == 45
    assert w1_meta["exercises"][0]["name"] == "Bench Press"
    assert w1_meta["exercises"][0]["weight_kg"] == 70.0

    w2 = client.post(
        "/api/v1/brain/items",
        headers=user_a,
        json={
            "type": "workout",
            "title": "Heavy Chest + Run",
            "date": today_iso,
            "tags": ["gym", "cardio"],
            "visibility": "solo",
            "metadata": {
                "workout_type": "strength",
                "duration_min": 50,
                "exercises": [
                    {"name": "Bench Press", "sets": 3, "reps": 6, "weight_kg": 75},
                    {"name": "Treadmill Run", "distance_km": 5.2},
                ],
            },
        },
    )
    assert w2.status_code == 200

    # 3. Search via semantic alias keyword ("travel documents") matches Passport memory!
    s_doc = client.get(
        "/api/v1/brain/items",
        headers=user_a,
        params={"q": "travel documents"},
    ).json()
    assert s_doc["count"] >= 1
    assert s_doc["items"][0]["id"] == mem_id

    # Search workout by exercise name + check deterministic PR & streak stats
    s_bench = client.get(
        "/api/v1/brain/items",
        headers=user_a,
        params={"q": "bench press", "type": "workout"},
    ).json()
    assert s_bench["count"] == 2
    stats = s_bench["workout_stats"]
    assert stats["current_streak_days"] == 2
    assert stats["best_streak_days"] == 2
    assert stats["workouts_7d"] == 2
    bench_pr = next(p for p in stats["exercise_prs"] if p["exercise"] == "Bench Press")
    assert bench_pr["max_weight_kg"] == 75.0
    assert bench_pr["sessions"] == 2

    # 4. Complete todo & verify briefing counts update
    done_resp = client.patch(
        f"/api/v1/brain/items/{todo_data['id']}",
        headers=user_a,
        json={"status": "done"},
    )
    assert done_resp.status_code == 200
    assert done_resp.json()["status"] == "done"
    assert done_resp.json().get("completed_at")

    brief = client.get("/api/v1/brain/briefing", headers=user_a).json()
    assert brief["counts"]["open_todos"] == 0
    assert brief["counts"]["pinned"] == 1
    assert brief["workout_stats"]["current_streak_days"] == 2


def test_brain_four_unified_mcp_tools(client: TestClient) -> None:
    key_resp = client.post("/api/v1/api-keys", json={"name": "Brain MCP Key"})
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

    # 1. Create memory, todo, and workout via brain_upsert
    mem = call_tool(
        1,
        "brain_upsert",
        {
            "type": "memory",
            "title": "Coffee Preference",
            "content": "Oat flat white, decaf after 3pm",
            "pinned": True,
            "tags": ["preferences"],
            "search_keywords": ["caffeine", "drinks", "espresso", "cafe"],
        },
    )
    assert mem["source"] == "gemini"
    assert mem["pinned"] is True

    todo = call_tool(
        2,
        "brain_upsert",
        {
            "type": "todo",
            "title": "Book MOT for car",
            "date": "2026-12-05",
            "tags": ["car"],
            "metadata": {"priority": "high"},
        },
    )
    assert todo["status"] == "open"

    workout = call_tool(
        3,
        "brain_upsert",
        {
            "type": "workout",
            "title": "Pull Day",
            "date": datetime.now(UTC).strftime("%Y-%m-%d"),
            "tags": ["gym"],
            "metadata": {
                "workout_type": "strength",
                "duration_min": 40,
                "exercises": [{"name": "Pull Ups", "sets": 4, "reps": 10}],
            },
        },
    )
    assert workout["type"] == "workout"

    # 2. Partial update via brain_upsert(id=..., status="done") without resending title
    completed = call_tool(4, "brain_upsert", {"id": todo["id"], "status": "done"})
    assert completed["status"] == "done"
    assert completed["title"] == "Book MOT for car"

    # 3. Search via keyword alias ("caffeine")
    search = call_tool(5, "brain_search", {"query": "caffeine"})
    assert search["count"] == 1
    assert search["items"][0]["id"] == mem["id"]

    # 4. Briefing returns pinned memory + workout streak
    briefing = call_tool(6, "brain_briefing", {})
    assert len(briefing["pinned_memories"]) == 1
    assert briefing["counts"]["open_todos"] == 0
    assert briefing["workout_stats"]["total_workouts"] == 1

    # 5. Batch brain_upsert (create 2 new items + patch existing item in 1 call)
    batch = call_tool(
        7,
        "brain_upsert",
        {
            "items": [
                {
                    "type": "todo",
                    "title": "Buy running shoes",
                    "date": "2026-12-10",
                    "metadata": {"priority": "medium"},
                },
                {
                    "type": "memory",
                    "title": "Shoe Size",
                    "content": "UK 9.5",
                    "search_keywords": ["footwear", "sneakers", "sizing"],
                },
                {"id": mem["id"], "pinned": False},
            ]
        },
    )
    assert batch["count"] == 3
    assert batch["items"][2]["pinned"] is False

    # 6. 1-call get_daily_snapshot combines net worth, spend, and brain briefing
    snap = call_tool(8, "get_daily_snapshot", {})
    assert "net_worth" in snap and "month_spend" in snap and "brain" in snap
    assert snap["brain"]["counts"]["open_todos"] == 1

    # 7. Delete via brain_delete
    deleted = call_tool(9, "brain_delete", {"id": todo["id"]})
    assert deleted["status"] == "deleted"


def test_recurring_todo_auto_rollover_and_bootstrap_briefing(client: TestClient) -> None:
    today = datetime.now(UTC).date()
    today_iso = today.isoformat()

    created = client.post(
        "/api/v1/brain/items",
        json={
            "type": "todo",
            "title": "Pay Rent",
            "date": today_iso,
            "tags": ["bills"],
            "visibility": "household",
            "metadata": {"priority": "high", "recurrence": "weekly"},
        },
    )
    assert created.status_code == 200
    todo_id = created.json()["id"]

    # Completing a recurring todo automatically spawns the next occurrence
    done = client.patch(f"/api/v1/brain/items/{todo_id}", json={"status": "done"})
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "done"
    nxt = body.get("next_occurrence")
    assert nxt is not None
    assert nxt["status"] == "open"
    assert nxt["title"] == "Pay Rent"
    assert nxt["date"] == (today + timedelta(days=7)).isoformat()
    assert nxt["metadata"]["recurrence"] == "weekly"

    # Bootstrap includes live brain_briefing with the newly spawned open todo
    boot = client.get("/api/v1/bootstrap")
    assert boot.status_code == 200
    brief = boot.json()["brain_briefing"]
    assert brief["counts"]["open_todos"] == 1
    assert brief["open_todos"][0]["id"] == nxt["id"]
