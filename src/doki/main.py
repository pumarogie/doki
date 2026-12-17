import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from doki.api import (
    einvoice,
    extract,
    idempotency,
    metrics,
    pdfa,
    render,
    reports,
    request_id,
    shared,
    webhooks,
)
from doki.infrastructure import db, logs, observability

log = logging.getLogger("doki")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logs.configure()
    observability.init_sentry("api")
    db.pool.open()
    try:
        yield
    finally:
        db.pool.close()


app = FastAPI(title="doki", lifespan=lifespan)
app.add_middleware(idempotency.IdempotencyMiddleware)
app.add_middleware(metrics.MetricsMiddleware)
app.add_middleware(request_id.RequestIdMiddleware)
app.include_router(metrics.router)
app.include_router(pdfa.router)
app.include_router(einvoice.router)
app.include_router(render.router)
app.include_router(extract.router)
app.include_router(reports.router)
app.include_router(webhooks.router)
app.include_router(shared.router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    # Never leak internals (engine, model, stack) to clients.
    rid = logs.request_id.get() or logs.new_id()
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"error": "internal_error", "request_id": rid}, status_code=500,
                        headers={"X-Request-ID": rid})
