import boto3
from fastapi.testclient import TestClient
from moto import mock_aws

from app.config import get_settings
from app.jobs.scheduler import handler as scheduler_handler
from app.main import create_app


def _create_mock_table(region: str, table_name: str) -> None:
    dynamodb = boto3.client("dynamodb", region_name=region)
    dynamodb.create_table(
        TableName=table_name,
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@mock_aws
def test_health_endpoint_reports_active_db(monkeypatch) -> None:
    monkeypatch.setenv("AWS_REGION", "eu-west-2")
    monkeypatch.setenv("TABLE_NAME", "ArcaTestTable")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    _create_mock_table("eu-west-2", "ArcaTestTable")

    client = TestClient(create_app())
    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "arca-api"
    assert payload["env"] == "test"
    assert payload["db"] == "active"


@mock_aws
def test_me_endpoint_local_fallback(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    client = TestClient(create_app())
    response = client.get("/api/v1/me")

    assert response.status_code == 200
    payload = response.json()
    assert payload["user_id"] == "local-dev-user"
    assert payload["env"] == "test"


@mock_aws
def test_scheduler_handler_runs_job(monkeypatch) -> None:
    monkeypatch.setenv("AWS_REGION", "eu-west-2")
    monkeypatch.setenv("TABLE_NAME", "ArcaTestTable")
    get_settings.cache_clear()

    _create_mock_table("eu-west-2", "ArcaTestTable")

    result = scheduler_handler({"job": "nightly_snapshot"})
    assert result["status"] == "ok"
    assert result["job"] == "nightly_snapshot"
    assert result["db"] == "active"
