# How Doki processes a document

Doki ships one Python package. The API and worker run as separate processes and share
PostgreSQL and blob storage. The CLI handles migrations, keys, tracing and evaluations.

| Package under `src/doki` | Owns |
| --- | --- |
| `api` | FastAPI routes, authentication, upload limits, replay and HTTP errors |
| `documents` | PDF processing, invoice validation, rendering, extraction and watermarks |
| `jobs` | PostgreSQL queue, scheduled work, handlers, retention and webhook events |
| `integrations` | Model calls, blob backends, email, SFTP and webhook transport |
| `billing` | API keys, rate limiting, page quotas and usage queries |
| `infrastructure` | Configuration, database pool, file metadata, secrets, logs and metrics |
| `evals` | Seeded invoice generation, field scoring and confidence calibration |

## Follow an extraction

1. `main.py` mounts the router in `api/extract.py`. The route checks product access,
   validates the PDF and fields, checks the quota and stores the document.
2. `jobs/queue.py` inserts a job with the API key ID, file ID, ordered field list and page count.
   The caller gets a job ID and can poll `GET /v1/jobs/{id}`.
3. `worker.py` registers handlers explicitly at startup. A worker locks one available row,
   increments the attempt number and commits before making external calls.
4. `jobs/extract.py` loads the file for the key's organization. `documents/extract.py` applies
   the schema, normalizes confidence and optionally verifies results through `integrations/llm.py`.
5. The handler charges usage. The queue checks the attempt number before publishing the result.
   Completion and inserts for all webhook endpoints commit together.

## Failure boundaries

A permanent error ends a job immediately. Transient errors back off from 30 seconds up to
one hour. Extraction and report handlers get three attempts. Webhook delivery gets eight.
After ten minutes a worker can reclaim a running job. An exhausted job fails without another
handler call. A superseded worker cannot overwrite the winning result.

Blob writes, billing and external deliveries have separate transaction boundaries. A crash
after a successful charge or delivery can repeat that action on retry. Receivers should
deduplicate webhook requests by event ID. Reports check the caller's quota before delivery and charge after a successful send.
The check does not reserve pages. A concurrent charge can still exhaust quota during delivery.

## Changing a boundary

Keep FastAPI imports in `api/` and `main.py`. Keep worker handlers out of API startup.
The CLI and worker must start without importing the web application. Run
`uv run pytest -q tests/unit/test_architecture.py` to check this in fresh Python processes.

Keep migrations in the repository-level `migrations/` directory, which the runtime image
copies alongside `src/`. Apply a new numbered migration for schema changes. The owner
role applies DDL and the application role performs DML.
