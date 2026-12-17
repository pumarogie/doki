"""Signed job-finished webhooks.

Signature header: `Doki-Signature: t=<unix ts>,v1=<hex hmac_sha256(secret, "<ts>.<raw body>")>`.
Receivers should recompute it and reject timestamps older than a few minutes.
"""
import hashlib
import hmac
import os
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from doki.integrations import deliver


def check_url(url: str) -> None:
    parts = urlsplit(url)
    allow_http = os.environ.get("DELIVERY_ALLOW_PRIVATE") == "1"
    if parts.scheme not in (("https", "http") if allow_http else ("https",)) or not parts.hostname:
        raise deliver.DeliveryError("webhook URL must be https://")
    if parts.username or parts.password:
        raise deliver.DeliveryError("webhook URL must not contain credentials")
    deliver.check_public_host(parts.hostname)


def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # a redirect could point into our own network


opener = urllib.request.build_opener(_NoRedirect)
