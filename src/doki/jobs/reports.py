from datetime import datetime
from zoneinfo import ZoneInfo

from psycopg.rows import DictRow

from doki.billing.usage import QuotaExceeded, charge, check_capacity
from doki.documents import render, watermark
from doki.documents.pdf import page_count
from doki.infrastructure import secrets, storage
from doki.infrastructure.db import connect
from doki.integrations import deliver
from doki.jobs.queue import PermanentError


def run(job: DictRow) -> dict[str, object]:
    with connect() as conn:
        s = conn.execute(
            """SELECT s.id, s.name, s.data, s.delivery, t.engine, t.source, k.organization_id, k.revoked_at,
                      caller.monthly_pages
               FROM schedule s JOIN template t ON t.id = s.template_id JOIN api_key k ON k.id = s.api_key_id
               JOIN api_key caller ON caller.organization_id = k.organization_id AND caller.id = %s
               WHERE s.id = %s""",
            (job["api_key_id"], job["params"]["schedule_id"]),
        ).fetchone()
    if s is None:
        raise PermanentError("schedule no longer exists")
    if s["revoked_at"] is not None:
        raise PermanentError("the API key that owns this schedule was revoked")
    try:
        pdf = watermark.stamp(render.render(s["engine"], s["source"], s["data"]))
    except render.TemplateError as e:
        raise PermanentError(f"template error: {str(e)[:500]}") from e

    pages = page_count(pdf)
    try:
        check_capacity(job["api_key_id"], s["monthly_pages"], pages)
    except QuotaExceeded as e:
        raise PermanentError("monthly page quota exceeded") from e

    filename = f"{s['name']}-{datetime.now(ZoneInfo('UTC')):%Y%m%d-%H%M}.pdf".replace("/", "_")
    file_id = storage.put(s["organization_id"], pdf, filename, "application/pdf")
    d = s["delivery"]
    try:
        if d["type"] == "email":
            deliver.email(d["to"], d["subject"], f"Attached: {s['name']}", filename, pdf)
            target = ", ".join(d["to"])
        else:
            target = deliver.sftp(d["host"], d["port"], d["username"], secrets.decrypt(d["password_enc"]),
                                  d["host_key"], d["directory"], filename, pdf)
    except deliver.DeliveryError as e:
        raise PermanentError(str(e)) from e

    try:
        charge(job["api_key_id"], "reports", "run_schedule", pages)
    except QuotaExceeded as e:
        raise PermanentError("monthly page quota exceeded") from e
    return {"delivered_to": target, "output_file_id": file_id}
