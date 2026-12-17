# Doki

Doki is a self-hosted HTTP API for generating, validating, and reading business documents.
Render a PDF from a template, check whether it meets PDF/A requirements, or extract invoice
fields with confidence scores and source pages. A background worker also runs scheduled
reports and delivers them by email or SFTP.

[Quickstart](#quickstart) · [API reference](#api-reference) · [Development](#development) · [Architecture](docs/architecture.md) · [Extraction evaluations](evals/README.md)

## Quickstart

You need Docker Compose, OpenSSL, curl, and a POSIX shell. The examples create their own
invoice and use the local mock extractor. No Anthropic API key is required.

### 1. Start Doki

Run these commands from a fresh checkout. The block creates a private `.env` file and
refuses to overwrite an existing one. Keep the same credentials when restarting with
existing database and object storage volumes.

```sh
git clone https://github.com/pumarogie/doki.git
cd doki
```

```sh
(
  umask 077
  set -C
  cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
DOKI_OWNER_PASSWORD=$(openssl rand -hex 24)
DOKI_APP_PASSWORD=$(openssl rand -hex 24)
MINIO_ROOT_PASSWORD=$(openssl rand -hex 24)
DOKI_SECRET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
EOF
)
docker compose up -d --build
curl -fsS --retry 30 --retry-connrefused --retry-delay 2 http://localhost:8000/health
```

When the API returns `{"status":"ok"}`, open the [interactive API docs](http://localhost:8000/docs).
[Mailpit](http://localhost:8025) captures local report emails. If startup stalls,
check `docker compose ps -a` and `docker compose logs migrate kosit api`.

### 2. Create a key and render an invoice

Keep using the same shell so the following commands can reuse the key. Doki stores only
its hash. Save the key now if you need it again.

```sh
DOKI_URL=http://localhost:8000
DOKI_KEY=$(docker compose exec -T api doki create-key \
  --org demo --products render,pdfa,extract)

curl -fsS "$DOKI_URL/v1/render" \
  -H "Authorization: Bearer $DOKI_KEY" \
  -H "Content-Type: application/json" \
  --data '{
    "engine": "typst",
    "source": "#let d = json(bytes(sys.inputs.data))\n= Invoice\nInvoice number: #d.number\n\nGross total: #d.total",
    "data": {"number": "INV-1042", "total": "119.00"},
    "pdfa": true
  }' --output invoice.pdf
```

Open `invoice.pdf` to see the rendered document. Validate the same file with veraPDF.

```sh
curl -fsS "$DOKI_URL/v1/pdfa/validate" \
  -H "Authorization: Bearer $DOKI_KEY" \
  -F file=@invoice.pdf
```

Check the JSON field `compliant`. A successful HTTP request can still report a
noncompliant document. Inspect `failed_rules` for details.

### 3. Extract fields in a background job

```sh
curl -fsS "$DOKI_URL/v1/extract" \
  -H "Authorization: Bearer $DOKI_KEY" \
  -F file=@invoice.pdf -F schema=invoice
```

The API returns HTTP 202 and a job ID, for example `{"job_id":42,"status":"queued"}`.
Replace `42` with the returned ID and poll until the status is `done` or `failed`.

```sh
JOB_ID=42
curl -fsS "$DOKI_URL/v1/jobs/$JOB_ID" -H "Authorization: Bearer $DOKI_KEY"
```

On success, look for `invoice_number` in `result.fields`. The mock extractor matches
`Label: value` lines. It should find `INV-1042` on page 1. Missing or low-confidence
fields appear in `result.uncertain_fields`. If a job stays queued, check
`docker compose logs worker`.

For model-based extraction, set `LLM_PROVIDER=claude` and `ANTHROPIC_API_KEY` in
`.env`, then run `docker compose up -d api worker`. This sends submitted PDFs to
Anthropic and can incur charges. Add `-F verify=true` to request a verification pass.

## API reference

Send `Authorization: Bearer <key>` on every product request. The key must include the
corresponding product scope. See [OpenAPI](http://localhost:8000/openapi.json) on your
running instance for request schemas.

| Scope | Endpoints | Behavior |
| --- | --- | --- |
| `render` | `POST /v1/render`, `/v1/templates` | Render Typst or HTML with JSON data. Store and reuse named templates. PDF/A output requires Typst. |
| `pdfa` | `POST /v1/pdfa/convert`, `POST /v1/pdfa/validate` | Convert to PDF/A-2b or 3b and validate with veraPDF. |
| `einvoice` | `POST /v1/einvoice/validate`, `POST /v1/einvoice/zugferd` | Validate XRechnung or EN 16931 invoices with KoSIT. Combine PDF and CII XML into ZUGFeRD. |
| `extract` | `POST /v1/extract` | Queue an invoice, delivery note, contract, or custom schema. Maximum 32 MiB and 100 pages. |
| `reports` | `/v1/schedules`, `POST /v1/schedules/{id}/run` | Schedule reports with cron and an IANA time zone, or run one immediately. SFTP requires a pinned host key. |

Any valid key can read its organization's jobs, files, and usage. Use
`GET /v1/files/{output_file_id}` to download a job's output and `GET /v1/usage` for
current UTC month totals by product and operation.

### Keys, quotas, and retries

```sh
docker compose exec api doki create-key --org acme --products render,reports \
  --rate-per-minute 120 --monthly-pages 5000
# To revoke a key, replace the example prefix with its actual prefix.
# docker compose exec api doki revoke-key --prefix ab12cd34
```

The prefix is the part between `dk_` and the next underscore. Revoking a key also stops
its schedules. A rate-limited request returns `429` with `Retry-After`. Exceeding a page
quota returns `402` on synchronous routes or can fail a background job.

For retryable POSTs, send an `Idempotency-Key` unique to the operation. Retry with the
same API key and identical request. A completed response is replayed with
`Idempotent-Replayed: true`. A request still running returns `409`. Reusing the key with
different input returns `422`. The worker purges keys older than 24 hours.

### Webhooks

Register an HTTPS endpoint with `POST /v1/webhooks` and a JSON body such as
`{"url":"https://example.com/doki"}`. Save the returned `whsec_…` secret immediately.
Doki sends `job.succeeded` or `job.failed` events when a job finishes.

1. Parse `Doki-Signature: t=<timestamp>,v1=<hex digest>` and reject stale timestamps.
2. Compute HMAC-SHA256 with the secret over the timestamp, a literal period, and the
   **raw request body**. Compare the hex digests in constant time.
3. Deduplicate deliveries by `Doki-Event-Id` and return a 2xx response.

Doki retries network failures, HTTP 408, 429, and 5xx responses. Other 4xx responses
are final. Redirects are never followed.

## Development

Use Python 3.13 and uv. Unit tests run without a database or model credentials.

```sh
uv sync --frozen
uv run ruff check src tests
uv run pyright src tests
uv run pytest -q tests/unit
```

For native development, install PostgreSQL, Ghostscript, veraPDF and Java. Configure
the process environment using [.env.example](.env.example). The database owner applies
migrations and the application connects as `doki_app`. See [role setup](docker/initdb.sh).

```sh
./scripts/fetch-kosit.sh
uv run playwright install --only-shell chromium
uv run doki migrate --url "$MIGRATE_DATABASE_URL"
uv run uvicorn doki.main:app --reload
# In a second terminal with the same environment
uv run python -m doki.worker
```

**Use a disposable test database.** The integration and end-to-end fixtures drop and
recreate the public schema. Set `DATABASE_URL` and `TEST_OWNER_DATABASE_URL` to the
application and owner connections for that same test database before running
`uv run pytest -q`. Docker powers the MinIO and SFTP tests. Override `TEST_MINIO_IMAGE`
or `TEST_SFTP_IMAGE` if you need a locally available image or native ARM build.

- [Architecture](docs/architecture.md) covers package boundaries, job recovery and delivery guarantees.
- [Extraction evaluations](evals/README.md) explains seeded comparisons and confidence calibration.
- [CI workflow](.github/workflows/ci.yml) builds the test image, runs checks and audits dependencies.

### Adding a product

1. Put document processing in `src/doki/documents/` and external service calls in `src/doki/integrations/`.
2. Add the scope to `src/doki/billing/keys.py` and update the database constraint in a new migration.
3. Guard the router in `src/doki/api/` with `require_product` and mount it in `src/doki/main.py`.
4. Register background handlers and retry budgets in `worker.register_handlers`.
5. Test product access, organization isolation, quotas, and failure responses.

## Operations

- Run migrations once before upgrading the API and worker. [Migration 010](migrations/010_monthly_usage.sql)
  blocks usage inserts while backfilling the current UTC month. Schedule a quiet window
  on large installations. Treat usage events as append-only.
- Share PostgreSQL, blob storage, and `DOKI_SECRET_KEY` across replicas. Each worker
  handles one job at a time. Monitor `doki_jobs_queued` and `doki_job_seconds` when scaling.
- Workers can reclaim jobs after ten minutes. A crash can repeat an external delivery.
  See [failure boundaries](docs/architecture.md#failure-boundaries).
- Requests with an idempotency key buffer up to twice `MAX_UPLOAD_BYTES` plus 1 MiB
  (101 MiB by default). Individual upload limits still apply. Larger requests return `413`.
- Stop the local stack with `docker compose down`. Keep the volumes to retain your data.
