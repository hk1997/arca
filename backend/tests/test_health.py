from fastapi.testclient import TestClient

from app.jobs.scheduler import handler as scheduler_handler


def test_health_endpoint_reports_active_db(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "arca-api"
    assert payload["env"] == "test"
    assert payload["db"] == "active"


def test_me_endpoint_local_fallback(client: TestClient) -> None:
    response = client.get("/api/v1/me")
    assert response.status_code == 200
    payload = response.json()
    assert payload["user_id"] == "local-dev-user"
    assert payload["default_currency"] == "GBP"
    assert payload["household_id"].startswith("hh_")


def test_scheduler_handler_runs_job(client: TestClient) -> None:
    # Ensure at least one household exists
    client.get("/api/v1/me")
    result = scheduler_handler({"job": "nightly_snapshot"})
    assert result["status"] == "ok"
    assert result["job"] == "nightly_snapshot"
    assert result["db"] == "active"
    assert result["processed_households"] == 1
