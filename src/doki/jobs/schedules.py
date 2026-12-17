from datetime import datetime
from zoneinfo import ZoneInfo

from croniter import croniter
from psycopg.types.json import Jsonb

from doki.infrastructure.db import connect


def next_run(cron: str, tz: str, after: datetime | None = None) -> datetime:
    base = (after or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
    return croniter(cron, base).get_next(datetime)


def enqueue_due(limit: int = 100) -> int:
    """Called by the worker every tick: turns due schedules into jobs and advances next_run_at."""
    with connect() as conn, conn.transaction():
        due = conn.execute(
            """SELECT s.id, s.api_key_id, s.cron, s.timezone FROM schedule s
               JOIN api_key k ON k.id = s.api_key_id
               WHERE s.enabled AND s.next_run_at <= now() AND k.revoked_at IS NULL
               ORDER BY s.next_run_at LIMIT %s FOR UPDATE OF s SKIP LOCKED""",
            (limit,),
        ).fetchall()
        for s in due:
            conn.execute(
                "INSERT INTO job (api_key_id, product, operation, params) VALUES (%s, 'reports', 'run_schedule', %s)",
                (s["api_key_id"], Jsonb({"schedule_id": s["id"]})),
            )
            # Runs missed while the worker was down collapse into this one catch-up run;
            # the next run is computed from now, so a long outage never floods the recipient.
            conn.execute("UPDATE schedule SET next_run_at = %s WHERE id = %s",
                         (next_run(s["cron"], s["timezone"]), s["id"]))
    return len(due)
