import json
import time
import urllib.error
import urllib.request

from psycopg.rows import DictRow

from doki.infrastructure import secrets
from doki.infrastructure.db import connect
from doki.integrations import deliver
from doki.integrations.webhooks import check_url, opener, sign
from doki.jobs.queue import PermanentError


def deliver_event(job: DictRow) -> dict[str, object]:
    params = job["params"]
    with connect() as conn:
        endpoint = conn.execute("SELECT url, secret_enc FROM webhook_endpoint WHERE id = %s",
                                (params["endpoint_id"],)).fetchone()
    if endpoint is None:
        raise PermanentError("webhook endpoint was deleted")
    try:
        check_url(endpoint["url"])  # DNS may have changed since the endpoint was created
    except deliver.DeliveryError as e:
        raise PermanentError(str(e)) from e
    body = json.dumps(params["event"], separators=(",", ":")).encode()
    timestamp = int(time.time())
    request = urllib.request.Request(endpoint["url"], data=body, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "doki-webhooks/1",
        "Doki-Signature": sign(secrets.decrypt(endpoint["secret_enc"]), timestamp, body),
        "Doki-Event-Id": params["event"]["id"],
    })
    try:
        with opener.open(request, timeout=10) as response:
            code = response.status
    except urllib.error.HTTPError as e:
        code = e.code
    # URLError / timeouts propagate: retried with backoff.
    if 200 <= code < 300:
        return {"delivered": True, "status_code": code}
    if code in (408, 429) or code >= 500:
        raise ConnectionError(f"webhook receiver answered {code}")  # retried
    raise PermanentError(f"webhook receiver rejected the event with HTTP {code}")
