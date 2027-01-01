from decimal import Decimal
from functools import lru_cache
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings


def to_ddb(value: Any) -> Any:
    """Recursively convert floats to Decimal for DynamoDB compatibility."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(round(value, 6)))
    if isinstance(value, dict):
        return {k: to_ddb(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [to_ddb(v) for v in value]
    return value


def from_ddb(value: Any) -> Any:
    """Recursively convert Decimal back to int/float for JSON serialization."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: from_ddb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_ddb(v) for v in value]
    return value


_DDB_CONFIG = Config(max_pool_connections=25, tcp_keepalive=True)


@lru_cache(maxsize=4)
def _cached_dynamodb_resource(region: str) -> Any:
    return boto3.resource("dynamodb", region_name=region, config=_DDB_CONFIG)


@lru_cache(maxsize=4)
def _cached_table(region: str, table_name: str) -> Any:
    return _cached_dynamodb_resource(region).Table(table_name)


def clear_db_cache() -> None:
    _cached_table.cache_clear()
    _cached_dynamodb_resource.cache_clear()


def get_dynamodb_resource() -> Any:
    settings = get_settings()
    if settings.app_env == "test":
        return boto3.resource("dynamodb", region_name=settings.aws_region)
    return _cached_dynamodb_resource(settings.aws_region)


def get_table() -> Any:
    settings = get_settings()
    if settings.app_env == "test":
        ddb = boto3.resource("dynamodb", region_name=settings.aws_region)
        return ddb.Table(settings.table_name)
    return _cached_table(settings.aws_region, settings.table_name)


def check_table_health() -> str:
    """Verify DynamoDB table reachability without mutating data."""
    try:
        table = get_table()
        return str(table.table_status).lower()
    except (ClientError, BotoCoreError):
        return "unreachable"


def put_item(item: dict[str, Any]) -> dict[str, Any]:
    table = get_table()
    table.put_item(Item=to_ddb(item))
    return from_ddb(item)


def put_item_conditional(
    item: dict[str, Any],
    *,
    condition_expression: str,
    expression_attribute_names: dict[str, str] | None = None,
    expression_attribute_values: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Write item only if ConditionExpression succeeds; return None on ConditionalCheckFailed."""
    table = get_table()
    kwargs: dict[str, Any] = {
        "Item": to_ddb(item),
        "ConditionExpression": condition_expression,
    }
    if expression_attribute_names:
        kwargs["ExpressionAttributeNames"] = expression_attribute_names
    if expression_attribute_values:
        kwargs["ExpressionAttributeValues"] = to_ddb(expression_attribute_values)
    try:
        table.put_item(**kwargs)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return None
        raise
    return from_ddb(item)


def get_item(pk: str, sk: str) -> dict[str, Any] | None:
    table = get_table()
    resp = table.get_item(Key={"pk": pk, "sk": sk})
    item = resp.get("Item")
    return from_ddb(item) if item else None


def delete_item(pk: str, sk: str) -> None:
    table = get_table()
    table.delete_item(Key={"pk": pk, "sk": sk})


def query_prefix(
    pk: str,
    sk_prefix: str,
    *,
    scan_index_forward: bool = True,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    table = get_table()
    kwargs: dict[str, Any] = {
        "KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(sk_prefix),
        "ScanIndexForward": scan_index_forward,
    }
    if limit is not None:
        kwargs["Limit"] = limit
    items: list[dict[str, Any]] = []
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key or (limit is not None and len(items) >= limit):
            break
        kwargs["ExclusiveStartKey"] = last_key
    return [from_ddb(i) for i in items]


def query_gsi1(gsi1pk: str, gsi1sk_prefix: str | None = None) -> list[dict[str, Any]]:
    table = get_table()
    expr = Key("gsi1pk").eq(gsi1pk)
    if gsi1sk_prefix:
        expr = expr & Key("gsi1sk").begins_with(gsi1sk_prefix)
    resp = table.query(IndexName="GSI1", KeyConditionExpression=expr)
    return [from_ddb(i) for i in resp.get("Items", [])]
