from psycopg import Connection
from psycopg.rows import DictRow

from doki.infrastructure.db import one


def take_token(conn: Connection[DictRow], api_key_id: int, rate_per_minute: int) -> int | None:
    """GCRA token bucket: `rate_per_minute` requests per minute, bursts of up to `rate_per_minute`.

    Decide against the locked row even when two requests create the first bucket together.
    """
    params = {"rate": rate_per_minute, "key": api_key_id}
    accepted = conn.execute(
        """INSERT INTO rate_limit_state AS bucket (api_key_id, tat)
           VALUES (%(key)s, now() + make_interval(secs => 60.0 / %(rate)s))
           ON CONFLICT (api_key_id) DO UPDATE
           SET tat = greatest(bucket.tat, now()) + make_interval(secs => 60.0 / %(rate)s)
           WHERE bucket.tat + make_interval(secs => 60.0 / %(rate)s) <= now() + interval '1 minute'
           RETURNING tat""",
        params,
    ).fetchone()
    if accepted:
        return None
    # The rejected upsert still holds the row lock until this transaction ends.
    row = one(
        conn,
        """SELECT ceil(extract(epoch FROM
                  tat + make_interval(secs => 60.0 / %(rate)s) - interval '1 minute' - now()))::int AS wait
           FROM rate_limit_state WHERE api_key_id = %(key)s""",
        params,
    )
    return max(1, row["wait"])
