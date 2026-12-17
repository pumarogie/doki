from psycopg import Connection
from psycopg.rows import DictRow

from doki.infrastructure import logs
from doki.infrastructure.db import connect, one


class QuotaExceeded(Exception):
    """The key's monthly page quota is used up."""


def pages_used_this_month(conn: Connection[DictRow], api_key_id: int) -> int:
    return one(
        conn,
        """SELECT coalesce(sum(pages), 0)::bigint AS pages FROM monthly_usage
           WHERE api_key_id = %s AND month_start = date_trunc('month', now() AT TIME ZONE 'UTC')::date""",
        (api_key_id,),
    )["pages"]


def _ensure_capacity(
    conn: Connection[DictRow], api_key_id: int, quota: int | None, page_count: int
) -> None:
    if quota is not None and pages_used_this_month(conn, api_key_id) + page_count > quota:
        raise QuotaExceeded


def check_capacity(api_key_id: int, quota: int | None, page_count: int) -> None:
    """Preflight only. The final charge checks again under a row lock."""
    if quota is not None:
        with connect() as conn:
            _ensure_capacity(conn, api_key_id, quota, page_count)


def charge(api_key_id: int, product: str, operation: str, page_count: int = 0) -> None:
    """Record usage, refusing when it would exceed the key's monthly page quota."""
    with connect() as conn, conn.transaction():
        quota = one(conn, "SELECT monthly_pages FROM api_key WHERE id = %s FOR UPDATE", (api_key_id,))["monthly_pages"]
        _ensure_capacity(conn, api_key_id, quota, page_count)
        conn.execute(
            """INSERT INTO usage_event (api_key_id, product, operation, page_count, request_id)
               VALUES (%s, %s, %s, %s, %s)""",
            (api_key_id, product, operation, page_count, logs.request_id.get()),
        )


def trace(request_id: str) -> DictRow | None:
    """Which key produced a document stamped with this trace id."""
    with connect() as conn:
        return conn.execute(
            """SELECT u.request_id, u.product, u.operation, u.created_at, k.prefix, k.organization_id, o.name AS organization
               FROM usage_event u JOIN api_key k ON k.id = u.api_key_id JOIN organization o ON o.id = k.organization_id
               WHERE u.request_id = %s ORDER BY u.created_at LIMIT 1""",
            (request_id,),
        ).fetchone()


def current_usage(organization_id: int) -> list[DictRow]:
    with connect() as conn:
        return conn.execute(
            """SELECT u.product, u.operation, sum(u.calls)::bigint AS calls, sum(u.pages)::bigint AS pages
               FROM monthly_usage u JOIN api_key k ON k.id = u.api_key_id
               WHERE k.organization_id = %s AND u.month_start = date_trunc('month', now() AT TIME ZONE 'UTC')::date
               GROUP BY u.product, u.operation ORDER BY u.product, u.operation""",
            (organization_id,),
        ).fetchall()
