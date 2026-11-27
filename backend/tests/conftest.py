from collections.abc import Generator

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from app.config import get_settings
from app.main import create_app


def create_mock_arca_table(region: str = "eu-north-1", table_name: str = "ArcaTestTable") -> None:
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
            {"AttributeName": "gsi1pk", "AttributeType": "S"},
            {"AttributeName": "gsi1sk", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI1",
                "KeySchema": [
                    {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                    {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    monkeypatch.setenv("AWS_REGION", "eu-north-1")
    monkeypatch.setenv("TABLE_NAME", "ArcaTestTable")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    # Avoid real outbound HTTP during tests
    monkeypatch.setattr(
        "app.services.market.get_fx_rates",
        lambda: {"GBP": 1.0, "USD": 1.25, "INR": 100.0, "EUR": 1.2},
    )
    monkeypatch.setattr(
        "app.services.market.get_live_quote",
        lambda ticker, fallback_price=0.0: {
            "ticker": ticker.upper(),
            "price": fallback_price * 1.1 if fallback_price else 100.0,
            "currency": "GBP" if ticker.upper().endswith(".L") else "USD",
            "day_change_pct": 1.5,
        },
    )

    with mock_aws():
        create_mock_arca_table()
        yield TestClient(create_app())
