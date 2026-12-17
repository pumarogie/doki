import logging

from psycopg.rows import DictRow

from doki.billing.usage import QuotaExceeded, charge
from doki.documents import extract as engine
from doki.infrastructure import storage
from doki.infrastructure.db import connect, one
from doki.integrations import llm
from doki.jobs.queue import PermanentError

log = logging.getLogger(__name__)


def run(job: DictRow) -> engine.Extraction:
    with connect() as conn:
        org_id = one(conn, "SELECT organization_id FROM api_key WHERE id = %s", (job["api_key_id"],))["organization_id"]
    found = storage.get(job["input_file_id"], org_id)
    if found is None:
        raise PermanentError("input file missing")
    _, pdf = found
    params = job["params"]
    try:
        result = engine.extract(pdf, dict(params["fields"]), verify=params["verify"])
    except llm.LLMError as e:
        log.warning("job %s: %s", job["id"], e)
        raise PermanentError("the document could not be processed") from e
    try:
        charge(job["api_key_id"], "extract", "extract", params["pages"])
    except QuotaExceeded as e:
        raise PermanentError("monthly page quota exceeded") from e
    return result
