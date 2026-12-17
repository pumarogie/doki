import logging
import time

from doki.infrastructure.logs import new_id, request_id


class RequestIdMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so the id stays in the same context as exception handlers."""

    def __init__(self, app) -> None:
        self.app = app
        self.log = logging.getLogger("doki.access")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        rid = new_id(headers.get(b"x-request-id", b"").decode("latin-1") or None)
        request_id.set(rid)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", [])
                message["headers"] = [*message["headers"], (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            self.log.info(
                "%s %s %s", scope["method"], scope["path"], status,
                extra={"method": scope["method"], "path": scope["path"], "status": status,
                       "duration_ms": round((time.perf_counter() - started) * 1000, 1)},
            )
