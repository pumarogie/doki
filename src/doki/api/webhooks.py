import secrets as pysecrets

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from doki.api.auth import Principal, any_key
from doki.infrastructure import secrets
from doki.infrastructure.db import connect, one
from doki.integrations import deliver
from doki.integrations.webhooks import check_url

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])

MAX_ENDPOINTS = 10


class EndpointIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: EndpointIn, principal: Principal = Depends(any_key)):
    try:
        check_url(body.url)
    except deliver.DeliveryError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    secret = f"whsec_{pysecrets.token_urlsafe(32)}"
    with connect() as conn:
        count = one(conn, "SELECT count(*) AS n FROM webhook_endpoint WHERE organization_id = %s",
                    (principal.organization_id,))["n"]
        if count >= MAX_ENDPOINTS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"at most {MAX_ENDPOINTS} webhook endpoints")
        row = one(conn, """INSERT INTO webhook_endpoint (organization_id, url, secret_enc) VALUES (%s, %s, %s)
                           RETURNING id, url, created_at""",
                  (principal.organization_id, body.url, secrets.encrypt(secret)))
    return {**row, "secret": secret}  # shown once


@router.get("")
def list_endpoints(principal: Principal = Depends(any_key)):
    with connect() as conn:
        return conn.execute("SELECT id, url, created_at FROM webhook_endpoint WHERE organization_id = %s ORDER BY id",
                            (principal.organization_id,)).fetchall()


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(endpoint_id: int, principal: Principal = Depends(any_key)):
    with connect() as conn:
        deleted = conn.execute("DELETE FROM webhook_endpoint WHERE id = %s AND organization_id = %s",
                               (endpoint_id, principal.organization_id)).rowcount
    if not deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "webhook endpoint not found")
