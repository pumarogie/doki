import os
import secrets as pysecrets
import time

from fastapi import APIRouter, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from doki.infrastructure.observability import (
    HTTP_REQUESTS,
    HTTP_SECONDS,
    refresh_queue_depth,
)

router = APIRouter(include_in_schema=False)


@router.get("/metrics")
def metrics(authorization: str | None = Header(default=None)):
    token = os.environ.get("METRICS_TOKEN")
    if not token:
        raise HTTPException(404)  # disabled unless a scrape token is configured
    if not authorization or not pysecrets.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401)
    refresh_queue_depth()
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class MetricsMiddleware:
    """Counts requests by route template (not raw path) to keep label cardinality bounded."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            if route != "/metrics":
                HTTP_REQUESTS.labels(scope["method"], route, str(status)).inc()
                HTTP_SECONDS.labels(route).observe(time.perf_counter() - started)
