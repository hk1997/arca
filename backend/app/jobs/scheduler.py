import logging
from datetime import UTC, datetime
from typing import Any

from app.db import check_table_health

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Entrypoint for EventBridge scheduled automation jobs."""
    job_name = event.get("job", "nightly_snapshot")
    db_status = check_table_health()
    ran_at = datetime.now(UTC).isoformat()

    logger.info("Executed scheduled job '%s' (db=%s) at %s", job_name, db_status, ran_at)
    return {
        "status": "ok",
        "job": job_name,
        "db": db_status,
        "ran_at": ran_at,
    }
