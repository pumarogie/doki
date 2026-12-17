# doki

One document engine, several PDF products behind one API key system:

| Product | Routes |
|---|---|
| `pdfa` | `POST /v1/pdfa/convert` (PDF/A-2b/3b), `POST /v1/pdfa/validate` (veraPDF) |
| `einvoice` | `POST /v1/einvoice/validate` (XRechnung/EN16931 via KoSIT; XML or ZUGFeRD PDF), `POST /v1/einvoice/zugferd` |
| `render` | `POST /v1/render` (Typst or HTML + JSON data), `/v1/templates` CRUD |
| `extract` | `POST /v1/extract` → job; fields with `value`, `confidence`, `source_page`, `uncertain_fields` |
| `reports` | `/v1/schedules` CRUD, `POST /v1/schedules/{id}/run`; cron + timezone, email or pinned-key SFTP delivery |

Shared: `GET /v1/jobs/{id}`, `GET /v1/files/{id}`, `GET /v1/usage`. Keys are scoped per product and carry
limits: requests per minute (429 + `Retry-After`) and an optional monthly page quota (402).

```sh
doki create-key --org acme --products pdfa,render --rate-per-minute 120 --monthly-pages 5000
doki revoke-key --prefix <prefix>        # the part after dk_ in the key
```

## Codebase

Start with the [architecture guide](docs/architecture.md) for a walkthrough of extraction,
billing, job recovery and webhook delivery. The three entry points are `doki.main:app`,
`python -m doki.worker` and the `doki` CLI.

| Test scope | Command | Dependencies |
| --- | --- | --- |
| Unit and package boundaries | `uv run pytest -q tests/unit` | Python environment only |
| Shared services | `uv run pytest -q tests/integration` | Disposable PostgreSQL, Ghostscript, Docker for S3 |
| Product workflows | `uv run pytest -q tests/e2e` | Disposable PostgreSQL, document tools, Chromium, Docker for SFTP |

## Webhooks

`POST /v1/webhooks {"url": "https://…"}` returns a `whsec_…` secret once. Every finished job sends
`job.succeeded` / `job.failed` as JSON with `Doki-Signature: t=<ts>,v1=<hmac>`, where
`hmac = HMAC-SHA256(secret, "<ts>." + raw_body)`. Verify it and reject old timestamps.
5xx/timeouts are retried; 4xx is final; redirects are never followed.

## Run with Docker

```sh
cp .env.example .env   # fill POSTGRES_PASSWORD, DOKI_OWNER_PASSWORD, DOKI_APP_PASSWORD, DOKI_SECRET_KEY
docker compose up -d --build
docker compose exec api doki create-key --org acme --products pdfa,einvoice,render,extract,reports
curl -H "Authorization: Bearer <key>" -F file=@doc.pdf localhost:8000/v1/pdfa/validate
```

API docs: http://localhost:8000/docs · Mail catcher: http://localhost:8025

Set `LLM_PROVIDER=claude` and `ANTHROPIC_API_KEY` for real extraction (default model `claude-sonnet-5`,
verification pass `claude-haiku-4-5`; override with `EXTRACT_MODEL` / `VERIFY_MODEL`).

## Develop locally

Needs Python 3.13, uv, Postgres, Ghostscript, veraPDF, Java (KoSIT) and Docker (SFTP tests).

```sh
uv sync
./scripts/fetch-kosit.sh
uv run playwright install chromium
uv run doki migrate --url postgresql://doki_owner@localhost/doki
uv run pytest
uv run uvicorn doki.main:app --reload    # API
uv run python -m doki.worker             # jobs + schedules
```

Database roles: migrations run as `doki_owner`; the app connects as `doki_app` (DML only).
See `docker/initdb.sh` for the grants.

## Scaling and upgrades

Run migrations once as the owner before starting updated API and worker processes. Migration
`010_monthly_usage.sql` groups the current UTC month's usage by key, product and operation.
It blocks usage inserts during the backfill, so schedule a quiet window on large installations.
The insert trigger keeps totals in the same transaction as each charge, including charges from
older processes. Treat usage events as append-only. Correcting current-month rows manually
requires rebuilding the affected totals. Retention removes prior months from the summary only.

API and worker replicas need the same PostgreSQL database, blob storage and `DOKI_SECRET_KEY`.
Use shared storage across hosts. Each worker processes one job at a time. Monitor
`doki_jobs_queued` and `doki_job_seconds` as you add workers. Budget database connections and
rendering processes per replica.

Workers can reclaim a job after ten minutes if it has attempts left. Otherwise it fails. Only its current attempt can update the result
and queue webhook deliveries. External work such as sending email can still repeat after
a timeout or crash. Deduplicate webhook retries by `Doki-Event-Id`.

POSTs with an `Idempotency-Key` buffer the request for hashing. The body limit is twice
`MAX_UPLOAD_BYTES` plus 1 MiB for multipart overhead (101 MiB by default). Larger requests
return 413. Individual file limits still apply.

## Extraction quality

`doki eval-extract --cases 50` renders 50 synthetic German/English invoices (varied layouts, date and
amount formats, missing fields) and reports per-field accuracy plus confidence calibration (ECE).
The default mock provider only checks the harness; set `LLM_PROVIDER=claude` for a real (paid) run and
gate with `--min-accuracy 0.95`. See the [evaluation guide](evals/README.md) for reproducible comparisons.

## CI

Use a disposable test database. The test session drops and recreates its public schema.
Set `TEST_MINIO_IMAGE` to an available MinIO image if the default test image is inaccessible.
Set `TEST_SFTP_IMAGE` to a native build of `atmoz/sftp` on ARM hosts where the default
image is unavailable. Build it from the upstream repository with
`docker build -f Dockerfile-alpine -t doki-test-sftp:local .` and set `TEST_SFTP_IMAGE=doki-test-sftp:local`.

`.github/workflows/ci.yml` runs ruff + pyright, then builds `docker build --target test` (the runtime image plus
dev dependencies and tests) and runs pytest against a Postgres service prepared by `docker/initdb.sh`
(`DOKI_DB=doki_test`). Reproduce locally:

```sh
docker build --target test -t doki:test .
# start postgres:17, run docker/initdb.sh against it, then:
docker run --rm -e DATABASE_URL=postgresql://doki_app:…@host/doki_test \
  -e TEST_OWNER_DATABASE_URL=postgresql://doki_owner:…@host/doki_test doki:test
```

## Adding a product

1. Put document processing in `src/doki/documents/` and external service calls in `integrations/`.
2. Add the product to `billing/keys.py` and update the database constraint in a new migration.
3. Guard the router in `api/<name>.py` with `require_product` and mount it in `main.py`.
4. For background work, enqueue a job and register its handler and retry budget in
   `worker.register_handlers`. Keep HTTP dependencies out of the handler.
5. Test product access, organization isolation, quota handling and failure responses.
