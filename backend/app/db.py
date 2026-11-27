from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings


def get_dynamodb_resource() -> Any:
    settings = get_settings()
    return boto3.resource("dynamodb", region_name=settings.aws_region)


def get_table() -> Any:
    settings = get_settings()
    return get_dynamodb_resource().Table(settings.table_name)


def check_table_health() -> str:
    """Verify DynamoDB table reachability without mutating data."""
    try:
        table = get_table()
        status = table.table_status
        return str(status).lower()
    except (ClientError, BotoCoreError):
        return "unreachable"
