"""Shared account registry for both HTTP services."""
import base64
import binascii
import hashlib
import json
import logging
import time
from threading import Lock
import os
from pathlib import Path
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from pydantic import constr
from verifyai.trajectory import Name, Schema
from app.utils.store import setting


class AccessFilter(logging.Filter):
    """Keep methods and status codes, scrub dynamic paths and query values."""
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            peer, method, _, version, status = record.args
            record.args = ("-", method, "/[redacted]", version, status)
        return True


logging.getLogger("uvicorn.access").addFilter(AccessFilter())
logging.getLogger("httpx").setLevel(logging.WARNING)


class Account(Schema):
    actor: Name
    tenant: constr(strict=True, regex=r"^[a-z0-9][a-z0-9_-]{0,62}\Z")
    role: constr(regex=r"^(viewer|operator|auditor|collector|agent)\Z")


def accounts():
    records = json.loads(Path(os.environ["VERIFYAI_ACCOUNTS"]).read_text())
    if not records:
        raise ValueError("Configure at least one account")
    return {digest: Account(**item) for digest, item in records.items()}


def authenticate(token):
    if not token:
        return None
    registry = accounts()
    local = registry.get(hashlib.sha256(token.encode()).hexdigest())
    if local:
        return local
    issuer = setting("VERIFYAI_OIDC_ISSUER")
    audience = setting("VERIFYAI_OIDC_AUDIENCE")
    key = setting("VERIFYAI_OIDC_PUBLIC_KEY")
    if issuer and audience and key:
        import jwt
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=issuer,
                                audience=audience, options={"require": ["sub", "exp", "iat"]})
        except jwt.InvalidTokenError:
            return None
        return registry.get("oidc:" + claims["sub"])
    return None


def legacy_access(scope, headers):
    # Shared legacy tables must never be exposed to every tenant in the registry.
    tenant = os.getenv("VERIFYAI_LEGACY_TENANT")
    if not tenant and not os.getenv("VERIFYAI_ACCOUNTS"):
        peer = scope.get("client") or ("",)
        try:
            host = urlsplit("//" + headers.get("host", "")).hostname
        except ValueError:
            return False
        return peer[0] in ("127.0.0.1", "::1", "testclient") and host in (
            "localhost", "127.0.0.1", "::1", "testserver")
    if not tenant or not os.getenv("VERIFYAI_ACCOUNTS"):
        return False
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() == "basic":
        try:
            token = base64.b64decode(token, validate=True).decode().partition(":")[2]
        except (ValueError, binascii.Error):
            return False
    elif scheme.lower() != "bearer":
        return False
    user = authenticate(token)
    return user and user.tenant == tenant and user.role == "operator"


class RequestGuard:
    """Bound incoming requests including chunked uploads before multipart parsing."""
    def __init__(self, app, legacy=False):
        self.app, self.legacy = app, legacy
        self.window = None
        self.counts = {}
        self.active = 0
        self.lock = Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        peer = (scope.get("client") or ("unknown",))[0]
        with self.lock:
            window = int(time.monotonic() // 60)
            if window != self.window:
                self.counts.clear()
                self.window = window
            limited = (self.active >= int(os.getenv("VERIFYAI_CONCURRENCY", "32"))
                       or self.counts.get(peer, 0) >= int(os.getenv("VERIFYAI_RPM", "600"))
                       or (peer not in self.counts and len(self.counts) >= 10000))
            if not limited:
                self.counts[peer] = self.counts.get(peer, 0) + 1
                self.active += 1
        if limited:
            return await JSONResponse({"detail": "Request limit reached"}, 429,
                headers={"Retry-After": "60"})(scope, receive, send)
        try:
            await self.handle(scope, receive, send)
        finally:
            with self.lock:
                self.active -= 1

    async def handle(self, scope, receive, send):
        headers = Headers(scope=scope)
        if self.legacy:
            if headers.get("sec-fetch-site") == "cross-site" or (
                headers.get("origin") and headers["origin"] !=
                scope["scheme"] + "://" + headers.get("host", "")):
                return await JSONResponse({"detail": "Origin denied"}, 403)(scope, receive, send)
            if not legacy_access(scope, headers):
                return await JSONResponse({"detail": "Operator authentication required"}, 401,
                    headers={"WWW-Authenticate": 'Basic realm="VerifyAI"'})(scope, receive, send)
        limit = int(os.getenv("VERIFYAI_REQUEST_BYTES", "8388608"))
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            body.extend(event.get("body", b""))
            if len(body) > limit:
                return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, send)
            if not event.get("more_body"):
                break

        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body)}

        async def secure(event):
            if event["type"] == "http.response.start":
                out = MutableHeaders(scope=event)
                out["cache-control"] = "no-store"
                out["x-content-type-options"] = "nosniff"
                out["x-frame-options"] = "DENY"
                out["content-security-policy"] = "frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
                out["permissions-policy"] = "camera=(), microphone=(), geolocation=()"
                out["referrer-policy"] = "no-referrer"
            await send(event)

        await self.app(scope, replay, secure)
