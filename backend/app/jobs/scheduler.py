import logging
from datetime import UTC, datetime
from typing import Any

from app.db import check_table_health, get_item, put_item, query_gsi1
from app.models import utc_now_iso
from app.modules.automations import generate_monthly_digest
from app.modules.goal_strategy import run_weekly_orphan_sweep_for_household
from app.modules.trackers import sync_wisdomhatch_for_household
from app.modules.wealth import capture_snapshot_for_household

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Entrypoint for EventBridge scheduled automation jobs."""
    job_name = str(event.get("job", "nightly_snapshot"))
    db_status = check_table_health()
    ran_at = datetime.now(UTC).isoformat()
    processed = 0

    scheduled_jobs = (
        "nightly_snapshot",
        "monthly_digest",
        "wisdomhatch_sync",
        "weekly_orphan_sweep",
    )
    if job_name in scheduled_jobs and db_status == "active":
        households = query_gsi1("HOUSEHOLDS", "HH#")
        for hh in households:
            hh_id = str(hh["household_id"])
            auto = get_item(f"HH#{hh_id}", f"AUTO#{job_name}")
            if auto and not auto.get("enabled", True):
                continue
            if job_name == "nightly_snapshot":
                capture_snapshot_for_household(hh_id)
            elif job_name == "monthly_digest":
                generate_monthly_digest(hh_id)
            elif job_name == "wisdomhatch_sync":
                sync_wisdomhatch_for_household(hh_id)
            elif job_name == "weekly_orphan_sweep":
                run_weekly_orphan_sweep_for_household(hh_id)
            if auto:
                auto["last_run"] = utc_now_iso()
                put_item(auto)
            processed += 1

    logger.info(
        "Executed scheduled job '%s' (db=%s, households=%d) at %s",
        job_name,
        db_status,
        processed,
        ran_at,
    )
    return {
        "status": "ok",
        "job": job_name,
        "db": db_status,
        "processed_households": processed,
        "ran_at": ran_at,
    }
