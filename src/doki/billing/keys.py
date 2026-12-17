import hashlib
import secrets

from doki.infrastructure.db import connect, one

PRODUCTS = ("pdfa", "einvoice", "render", "extract", "reports")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(organization_id: int, products: list[str], rate_per_minute: int = 60, monthly_pages: int | None = None) -> str:
    """Create an API key and return the plaintext once; only its hash is stored."""
    unknown = set(products) - set(PRODUCTS)
    if unknown:
        raise ValueError(f"unknown products: {sorted(unknown)}")
    prefix = secrets.token_hex(4)
    key = f"dk_{prefix}_{secrets.token_urlsafe(32)}"
    with connect() as conn:
        key_id = one(
            conn,
            """INSERT INTO api_key (organization_id, prefix, key_hash, rate_per_minute, monthly_pages)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (organization_id, prefix, hash_key(key), rate_per_minute, monthly_pages),
        )["id"]
        for p in products:
            conn.execute("INSERT INTO api_key_product (api_key_id, product) VALUES (%s, %s)", (key_id, p))
    return key


def revoke_key(prefix: str) -> bool:
    with connect() as conn:
        return conn.execute(
            "UPDATE api_key SET revoked_at = now() WHERE prefix = %s AND revoked_at IS NULL", (prefix,)
        ).rowcount == 1
