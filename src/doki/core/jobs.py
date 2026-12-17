import logging
import time
from collections.abc import Callable

from psycopg.types.json import Jsonb

from doki import logs
from doki.db import connect, one

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
STALE_AFTER = "10 minutes"


class PermanentError(Exception):
    """Retrying won't help. The message is shown to the client."""


# (product, operation) -> handler(job) -> result dict.
# A result key "output_file_id" is moved into job.output_file_id.
Handler = Callable[[dict], dict]
HANDLERS: dict[tuple[str, str], Handler] = {}
ATTEMPTS: dict[tuple[str, str], int] = {}


def handler(product: str, operation: str, max_attempts: int = MAX_ATTEMPTS):
    def register(fn: Handler) -> Handler:
        HANDLERS[(product, operation)] = fn
        ATTEMPTS[(product, operation)] = max_attempts
        return fn
    return register


def _max_attempts(job: dict) -> int:
    return ATTEMPTS.get((job["product"], job["operation"]), MAX_ATTEMPTS)


def enqueue(api_key_id: int, product: str, operation: str, params: dict, input_file_id: int | None = None) -> int:
    with connect() as conn:
        return one(
            conn,
            """INSERT INTO job (api_key_id, product, operation, params, input_file_id)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (api_key_id, product, operation, Jsonb(params), input_file_id),
        )["id"]


def claim() -> dict | None:
    with connect() as conn:
        # Reclaim one abandoned attempt without locking the entire stale backlog.
        stale = conn.execute(
            """UPDATE job SET started_at = now(), attempts = attempts + 1
               WHERE id = (SELECT id FROM job WHERE status = 'running'
                           AND started_at < now() - %s::interval
                           ORDER BY started_at FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING id, api_key_id, product, operation, params, input_file_id, attempts""",
            (STALE_AFTER,),
        ).fetchone()
        if stale:
            return stale
        return conn.execute(
            """UPDATE job SET status = 'running', started_at = now(), attempts = attempts + 1
               WHERE id = (SELECT id FROM job WHERE status = 'queued' AND run_after <= now()
                           ORDER BY run_after FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING id, api_key_id, product, operation, params, input_file_id, attempts""",
        ).fetchone()


def _complete(job: dict, *, result: dict | None = None, error: str | None = None) -> str:
    """Only the current attempt may publish a result and queue its deliveries."""
    from doki import webhooks

    status = "failed" if error is not None else "done"
    output = result.pop("output_file_id", None) if result is not None else None
    with connect() as conn:
        row = conn.execute(
            """UPDATE job SET status = %s, result = %s, output_file_id = %s, error = %s, finished_at = now()
               WHERE id = %s AND status = 'running' AND attempts = %s
               RETURNING id, api_key_id, product, operation, status, error, output_file_id""",
            (status, Jsonb(result) if result is not None else None, output, error, job["id"], job["attempts"]),
        ).fetchone()
        if row is None:
            return "superseded"
        if row["product"] != "webhooks":
            webhooks.emit(conn, row)
    return status


def _retry(job: dict) -> str:
    with connect() as conn:
        updated = conn.execute(
            """UPDATE job SET status = 'queued', started_at = NULL,
                      run_after = now() + make_interval(secs => least(30 * power(2, attempts - 1), 3600))
               WHERE id = %s AND status = 'running' AND attempts = %s""",
            (job["id"], job["attempts"]),
        ).rowcount
    return "retry" if updated else "superseded"


def run_once() -> bool:
    """Claim and run one job. Returns False when the queue is empty."""
    job = claim()
    if job is None:
        return False
    fn = HANDLERS.get((job["product"], job["operation"]))
    token = logs.request_id.set(f"job-{job['id']}")
    started = time.perf_counter()
    outcome = "error"
    try:
        if fn is None:
            raise PermanentError("unsupported operation")
        result = fn(job)
    except PermanentError as e:
        outcome = _complete(job, error=str(e))
    except Exception:
        # Details go to logs only; clients see a generic message.
        log.exception("job %s failed (attempt %s)", job["id"], job["attempts"])
        if job["attempts"] < _max_attempts(job):
            outcome = _retry(job)
        else:
            outcome = _complete(job, error="processing failed")
    else:
        outcome = _complete(job, result=result)
    finally:
        from doki.observability import JOB_SECONDS, JOBS

        JOBS.labels(job["product"], job["operation"], outcome).inc()
        JOB_SECONDS.labels(job["product"], job["operation"]).observe(time.perf_counter() - started)
        logs.request_id.reset(token)
    return True


def get(job_id: int, organization_id: int) -> dict | None:
    with connect() as conn:
        return conn.execute(
            """SELECT j.id, j.product, j.operation, j.status, j.result, j.error, j.attempts,
                      j.output_file_id, j.created_at, j.finished_at
               FROM job j JOIN api_key k ON k.id = j.api_key_id
               WHERE j.id = %s AND k.organization_id = %s""",
            (job_id, organization_id),
        ).fetchone()
