from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from doki.api.auth import Principal, any_key
from doki.billing.usage import current_usage
from doki.infrastructure import db, storage
from doki.jobs import queue as jobs

router = APIRouter()


@router.get("/health")
def health():
    with db.connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@router.get("/v1/jobs/{job_id}")
def get_job(job_id: int, principal: Principal = Depends(any_key)):
    job = jobs.get(job_id, principal.organization_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@router.get("/v1/files/{file_id}", response_class=Response)
def get_file(file_id: int, principal: Principal = Depends(any_key)):
    found = storage.get(file_id, principal.organization_id)
    if found is None:
        raise HTTPException(404, "file not found")
    meta, data = found
    return Response(data, media_type=meta["content_type"],
                    headers={"Content-Disposition": f'attachment; filename="file-{meta["id"]}"'})


@router.get("/v1/usage")
def usage(principal: Principal = Depends(any_key)):
    return {"period": "current_month", "usage": current_usage(principal.organization_id)}
