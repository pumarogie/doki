from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from doki.billing.keys import PRODUCTS, hash_key
from doki.billing.rate_limit import take_token
from doki.billing.usage import QuotaExceeded, charge, check_capacity
from doki.infrastructure.db import connect

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    api_key_id: int
    organization_id: int
    products: frozenset[str]
    rate_per_minute: int
    monthly_pages: int | None


def _principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing API key")
    with connect() as conn:
        row = conn.execute(
            """SELECT k.id, k.organization_id, k.rate_per_minute, k.monthly_pages,
                      coalesce(array_agg(p.product) FILTER (WHERE p.product IS NOT NULL), '{}') AS products
               FROM api_key k LEFT JOIN api_key_product p ON p.api_key_id = k.id
               WHERE k.key_hash = %s AND k.revoked_at IS NULL
               GROUP BY k.id""",
            (hash_key(creds.credentials),),
        ).fetchone()
        if row is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid API key")
        retry_after = take_token(conn, row["id"], row["rate_per_minute"])
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    return Principal(row["id"], row["organization_id"], frozenset(row["products"]), row["rate_per_minute"], row["monthly_pages"])


def require_product(product: str):
    assert product in PRODUCTS, product

    def dep(principal: Principal = Depends(_principal)) -> Principal:
        if product not in principal.products:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "API key not enabled for this product")
        return principal

    return dep


any_key = _principal


def record_usage(principal: Principal, product: str, operation: str, page_count: int = 0) -> None:
    """Sync-route variant of charge(): the work is already done, so over-quota becomes a 402."""
    try:
        charge(principal.api_key_id, product, operation, page_count)
    except QuotaExceeded:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, "monthly page quota exceeded")


def check_quota(principal: Principal, page_count: int) -> None:
    """Cheap pre-check before enqueuing work; the job charges for real when it runs."""
    try:
        check_capacity(principal.api_key_id, principal.monthly_pages, page_count)
    except QuotaExceeded as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, "monthly page quota exceeded") from exc
