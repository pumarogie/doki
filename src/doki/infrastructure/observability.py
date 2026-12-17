"""Error tracking (Sentry, opt-in via SENTRY_DSN) and Prometheus metrics."""
import os

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
)

HTTP_REQUESTS = Counter("doki_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_SECONDS = Histogram("doki_http_request_seconds", "HTTP request duration", ["route"],
                         buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
JOBS = Counter("doki_jobs_total", "Finished job attempts", ["product", "operation", "outcome"])
JOB_SECONDS = Histogram("doki_job_seconds", "Job run time", ["product", "operation"],
                        buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300))
TOOL_SECONDS = Histogram("doki_tool_seconds", "External engine call time", ["tool"],
                         buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
QUEUE_DEPTH = Gauge("doki_jobs_queued", "Jobs waiting to run")

def init_sentry(component: str) -> bool:
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
        release=os.environ.get("SENTRY_RELEASE"),
        traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0")),
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        server_name=component,
    )
    return True


def refresh_queue_depth() -> None:
    from doki.infrastructure.db import connect, one

    with connect() as conn:
        QUEUE_DEPTH.set(one(conn, "SELECT count(*) AS n FROM job WHERE status = 'queued'")["n"])
