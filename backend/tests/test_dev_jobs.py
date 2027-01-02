"""Unit tests for the runner-agnostic DevJob queue (`/api/v1/dev/jobs`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import delete_item, get_item, put_item


def test_dev_job_plan_first_full_lifecycle(client: TestClient) -> None:
    # 1. Queue a new plan_first feature job (verifying optional issue_url/issue_number fields too)
    gh_res = client.post(
        "/api/v1/dev/jobs",
        json={
            "title": "Direct GitHub issue job",
            "description": "Ingested from GitHub issue #12.",
            "source": "github",
            "issue_url": "https://github.com/hk1997/arca/issues/12",
            "issue_number": 12,
        },
    )
    assert gh_res.status_code == 201
    assert gh_res.json()["issue_number"] == 12
    assert gh_res.json()["source"] == "github"
    # Cancel it so the rest of this test focuses on the primary job
    client.post(f"/api/v1/dev/jobs/{gh_res.json()['id']}/action", json={"action": "cancel"})

    create_res = client.post(
        "/api/v1/dev/jobs",
        json={
            "title": "Add recurring bills widget",
            "description": "Show upcoming recurring bills on the Home dashboard.",
            "rationale": "Avoid missing monthly bill due dates.",
            "acceptance_criteria": [
                "HomeView displays bills due in next 14 days",
                "Unit tests pass",
            ],
            "scope": ["backend", "frontend"],
            "mode": "plan_first",
            "priority": "high",
        },
    )
    assert create_res.status_code == 201
    job = create_res.json()
    job_id = job["id"]
    assert job_id.startswith("feat_")
    assert job["status"] == "queued"
    assert job["schema_version"] == 1
    assert job["allow_protected_paths"] is False

    # 2. List jobs (newest first, status filter works)
    list_res = client.get("/api/v1/dev/jobs", params={"status": "queued"})
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["id"] == job_id

    # 3. Worker claims job -> enters planning phase
    claim_res = client.post(
        "/api/v1/dev/jobs/claim",
        json={
            "runner_id": "mac-studio",
            "executor_kind": "agy_local",
            "lease_seconds": 900,
        },
    )
    assert claim_res.status_code == 200
    claimed = claim_res.json()
    assert claimed["claimed"] is True
    assert claimed["phase"] == "plan"
    assert claimed["job"]["status"] == "planning"
    assert claimed["job"]["runner_id"] == "mac-studio"

    # Second claim while lease is active returns nothing
    claim2 = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-air", "executor_kind": "agy_local"},
    )
    assert claim2.status_code == 200
    assert claim2.json()["claimed"] is False

    # Different runner cannot hijack active lease
    hijack = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={"runner_id": "mac-air", "status": "failed", "error": "hijack"},
    )
    assert hijack.status_code == 409

    # 4. Planner posts plan -> awaiting_approval
    plan_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={
            "runner_id": "mac-studio",
            "status": "awaiting_approval",
            "summary": "Plan ready",
            "plan_markdown": "## Plan\n- Add endpoint\n- Add card",
        },
    )
    assert plan_res.status_code == 200
    assert plan_res.json()["status"] == "awaiting_approval"
    assert plan_res.json()["has_plan"] is True
    assert plan_res.json()["lease_expires_at"] == ""

    # 4b. Requesting revision on awaiting_approval MUST re-enter planning, NOT build!
    plan_rev = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "request_revision", "comment": "Also include unit tests for empty state"},
    )
    assert plan_rev.status_code == 200
    assert plan_rev.json()["status"] == "needs_revision"
    assert plan_rev.json()["revision_target"] == "plan"

    reclaim_plan = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-studio", "executor_kind": "agy_local"},
    )
    assert reclaim_plan.status_code == 200
    assert reclaim_plan.json()["claimed"] is True
    assert reclaim_plan.json()["phase"] == "plan"
    assert reclaim_plan.json()["job"]["status"] == "planning"

    plan_res2 = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={
            "runner_id": "mac-studio",
            "status": "awaiting_approval",
            "summary": "Revised plan ready",
            "plan_markdown": "## Revised Plan\n- Add endpoint\n- Add empty state test",
        },
    )
    assert plan_res2.status_code == 200

    # 5. User approves plan
    approve_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "approve", "comment": "Looks great, go ahead"},
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "approved"

    # 6. Worker claims approved job -> build phase
    claim_build = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-studio", "executor_kind": "agy_local"},
    )
    assert claim_build.status_code == 200
    assert claim_build.json()["claimed"] is True
    assert claim_build.json()["phase"] == "build"
    assert claim_build.json()["job"]["status"] == "building"

    # Heartbeat extends lease and merges artifacts
    hb = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={
            "runner_id": "mac-studio",
            "status": "building",
            "summary": "Running pytest",
            "extend_lease_seconds": 1200,
            "artifacts": {"step": "pytest"},
        },
    )
    assert hb.status_code == 200
    assert hb.json()["artifacts"] == {"step": "pytest"}

    # 7. Worker reports PR open (artifacts merged, not overwritten)
    pr_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={
            "runner_id": "mac-studio",
            "status": "pr_open",
            "summary": "Opened PR #42",
            "branch_name": f"feat/arca-{job_id}-add-recurring-bills-widget",
            "pr_url": "https://github.com/hk1997/arca/pull/42",
            "pr_number": 42,
            "artifacts": {"changed_files": ["frontend/src/views/HomeView.tsx"]},
        },
    )
    assert pr_res.status_code == 200
    assert pr_res.json()["pr_number"] == 42
    assert pr_res.json()["status"] == "pr_open"
    assert pr_res.json()["artifacts"]["step"] == "pytest"
    assert pr_res.json()["artifacts"]["changed_files"] == ["frontend/src/views/HomeView.tsx"]

    # 8. User requests revision on open PR (comment required)
    bad_rev = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "request_revision", "comment": "   "},
    )
    assert bad_rev.status_code == 422

    rev_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "request_revision", "comment": "Use emerald badge color"},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["status"] == "needs_revision"
    assert rev_res.json()["revision_target"] == "revise"

    # 9. Worker claims revision -> revise phase (existing branch present)
    claim_rev = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-studio", "executor_kind": "agy_local"},
    )
    assert claim_rev.status_code == 200
    assert claim_rev.json()["claimed"] is True
    assert claim_rev.json()["phase"] == "revise"
    assert claim_rev.json()["job"]["status"] == "building"

    # 10. User marks complete -> late runner update MUST be rejected (409)
    done_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "complete", "comment": "Merged PR #42"},
    )
    assert done_res.status_code == 200
    assert done_res.json()["status"] == "completed"

    late_update = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={"runner_id": "mac-studio", "status": "pr_open", "summary": "Stale update"},
    )
    assert late_update.status_code == 409


def test_auto_pr_mode_expired_revise_lease_and_requeue(client: TestClient) -> None:
    res = client.post(
        "/api/v1/dev/jobs",
        json={
            "title": "Fix typo in SpendView",
            "description": "Change 'Categorise' to 'Categorize' in SpendView.",
            "mode": "auto_pr",
            "priority": "low",
        },
    )
    assert res.status_code == 201
    job_id = res.json()["id"]

    # Claim skips planning straight to build
    claim = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-1", "executor_kind": "agy_local"},
    )
    assert claim.status_code == 200
    assert claim.json()["claimed"] is True
    assert claim.json()["phase"] == "build"

    # Simulate an active revise lease expiring mid-run
    me = client.get("/api/v1/me").json()
    hh_id = me["household_id"]
    raw = get_item(f"HH#{hh_id}", f"DEVJOB#{job_id}")
    assert raw is not None
    raw["branch_name"] = f"feat/arca-{job_id}-fix-typo"
    raw["active_phase"] = "revise"
    raw["lease_expires_at"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    put_item(raw)

    # Expired lease blocks old runner from updating before reclaim
    expired_upd = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={"runner_id": "mac-1", "status": "failed", "error": "too late"},
    )
    assert expired_upd.status_code == 409

    # Another runner reclaims the expired revise job and preserves phase='revise'
    reclaim = client.post(
        "/api/v1/dev/jobs/claim",
        json={"runner_id": "mac-2", "executor_kind": "agy_remote"},
    )
    assert reclaim.status_code == 200
    assert reclaim.json()["claimed"] is True
    assert reclaim.json()["phase"] == "revise"
    assert reclaim.json()["job"]["runner_id"] == "mac-2"
    assert reclaim.json()["job"]["executor_kind"] == "agy_remote"

    # Cancel prevents subsequent runner update from resurrecting job
    cancel_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "cancel"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    resurrect = client.post(
        f"/api/v1/dev/jobs/{job_id}/runner-update",
        json={"runner_id": "mac-2", "status": "pr_open", "summary": "Should fail"},
    )
    assert resurrect.status_code == 409

    # Requeue resets branch/PR state cleanly and makes job claimable again
    req_res = client.post(
        f"/api/v1/dev/jobs/{job_id}/action",
        json={"action": "requeue", "comment": "Try fresh"},
    )
    assert req_res.status_code == 200
    assert req_res.json()["status"] == "queued"
    assert req_res.json()["branch_name"] == ""
    assert req_res.json()["pr_url"] == ""


def test_priority_ordering_pagination_and_api_key_route(client: TestClient) -> None:
    # Create Personal API Key for owner (mirrors real Mac worker auth)
    key_resp = client.post("/api/v1/api-keys", json={"name": "Mac Worker"})
    assert key_resp.status_code == 200
    api_key = key_resp.json()["api_key"]

    low = client.post(
        "/api/v1/dev/jobs",
        json={"title": "Low priority task", "description": "Do later please.", "priority": "low"},
    ).json()
    high = client.post(
        "/api/v1/dev/jobs",
        json={"title": "High priority task", "description": "Do first please.", "priority": "high"},
    ).json()
    other_repo = client.post(
        "/api/v1/dev/jobs",
        json={
            "title": "Other repo task",
            "description": "Belongs to another repository.",
            "priority": "high",
            "target_repo": "hk1997/other",
        },
    ).json()
    assert other_repo["target_repo"] == "hk1997/other"

    # Worker polls via /api/key/v1/dev/jobs/claim with X-API-Key
    claim = client.post(
        "/api/key/v1/dev/jobs/claim",
        headers={"X-API-Key": api_key},
        json={"runner_id": "mac-key-runner", "executor_kind": "agy_local"},
    )
    assert claim.status_code == 200
    assert claim.json()["claimed"] is True
    assert claim.json()["job"]["id"] == high["id"]

    # Pagination & include_plan preview check
    long_plan = "P" * 350
    client.post(
        f"/api/key/v1/dev/jobs/{high['id']}/runner-update",
        headers={"X-API-Key": api_key},
        json={
            "runner_id": "mac-key-runner",
            "status": "awaiting_approval",
            "plan_markdown": long_plan,
        },
    )
    page1 = client.get("/api/v1/dev/jobs", params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    assert page1.json()["total"] == 3
    assert page1.json()["count"] == 2
    worker_info = page1.json()["worker"]
    assert worker_info is not None
    assert worker_info["runner_id"] == "mac-key-runner"
    assert worker_info["executor_kind"] == "agy_local"
    assert worker_info["online"] is True
    high_row = next(i for i in page1.json()["items"] if i["id"] == high["id"])
    assert "plan_markdown" not in high_row
    assert high_row["has_plan"] is True
    assert high_row["plan_preview"].endswith("…")

    # Next claim picks low priority (other_repo is ignored)
    claim2 = client.post(
        "/api/key/v1/dev/jobs/claim",
        headers={"X-API-Key": api_key},
        json={"runner_id": "mac-key-runner", "executor_kind": "agy_local"},
    )
    assert claim2.json()["claimed"] is True
    assert claim2.json()["job"]["id"] == low["id"]


def test_owner_fail_closed_and_security_validation(client: TestClient) -> None:
    owner_me = client.get("/api/v1/me").json()
    hh_id = owner_me["household_id"]

    # Seed a linked partner profile in the same household
    put_item(
        {
            "pk": "USER#partner-user",
            "sk": "PROFILE",
            "user_id": "partner-user",
            "email": "partner@arca.local",
            "name": "Partner",
            "household_id": hh_id,
            "default_currency": "GBP",
        }
    )
    partner_headers = {
        "x-dev-user-id": "partner-user",
        "x-dev-user-email": "partner@arca.local",
    }

    # Owner creates a job first
    job_id = client.post(
        "/api/v1/dev/jobs",
        json={"title": "Owner feature", "description": "Valid feature request."},
    ).json()["id"]

    # Partner blocked on EVERY dev_jobs endpoint
    assert client.post(
        "/api/v1/dev/jobs",
        headers=partner_headers,
        json={"title": "Blocked", "description": "Partner cannot create."},
    ).status_code == 403
    assert client.get("/api/v1/dev/jobs", headers=partner_headers).status_code == 403
    assert client.get(f"/api/v1/dev/jobs/{job_id}", headers=partner_headers).status_code == 403
    assert (
        client.post(
            f"/api/v1/dev/jobs/{job_id}/action",
            headers=partner_headers,
            json={"action": "cancel"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/dev/jobs/claim",
            headers=partner_headers,
            json={"runner_id": "evil-runner"},
        ).status_code
        == 403
    )

    # Security validations for owner
    # 1. allow_protected_paths + auto_pr rejected
    assert (
        client.post(
            "/api/v1/dev/jobs",
            json={
                "title": "Auto protected",
                "description": "Trying to bypass plan approval.",
                "mode": "auto_pr",
                "allow_protected_paths": True,
            },
        ).status_code
        == 422
    )
    # 2. Invalid target_repo & leading-dash base_branch rejected
    assert (
        client.post(
            "/api/v1/dev/jobs",
            json={
                "title": "Bad repo test",
                "description": "Invalid repo format.",
                "target_repo": "not-a-repo",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/dev/jobs",
            json={
                "title": "Flag injection",
                "description": "Leading dash branch should fail.",
                "base_branch": "--upload-pack=evil",
            },
        ).status_code
        == 422
    )
    # 3. Whitespace-only title rejected
    assert (
        client.post(
            "/api/v1/dev/jobs",
            json={"title": "     ", "description": "Valid description text."},
        ).status_code
        == 422
    )
    # 4. Fail-closed when household META is missing created_by
    delete_item(f"HH#{hh_id}", "META")
    assert client.get("/api/v1/dev/jobs").status_code == 403


@pytest.mark.parametrize(
    ("action", "expected_status"),
    [
        ("approve", 404),
        ("cancel", 404),
        ("requeue", 404),
    ],
)
def test_nonexistent_job_returns_404(
    client: TestClient, action: str, expected_status: int
) -> None:
    res = client.post("/api/v1/dev/jobs/feat_missing/action", json={"action": action})
    assert res.status_code == expected_status
