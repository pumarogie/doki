import secrets as pysecrets
import time

from psycopg import Connection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb


def emit(conn: Connection[DictRow], row: DictRow) -> None:
    """Queue all deliveries in the transaction that finishes the source job."""
    event = {
        "id": f"evt_{pysecrets.token_hex(12)}",
        "type": "job.succeeded" if row["status"] == "done" else "job.failed",
        "created": int(time.time()),
        "data": {"job_id": row["id"], "product": row["product"], "operation": row["operation"],
                 "status": row["status"], "error": row["error"], "output_file_id": row["output_file_id"]},
    }
    conn.execute(
        """INSERT INTO job (api_key_id, product, operation, params)
           SELECT k.id, 'webhooks', 'deliver', jsonb_build_object('endpoint_id', e.id, 'event', %s::jsonb)
           FROM api_key k JOIN webhook_endpoint e ON e.organization_id = k.organization_id
           WHERE k.id = %s""",
        (Jsonb(event), row["api_key_id"]),
    )
