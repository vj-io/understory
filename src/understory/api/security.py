"""Security headers, sign-in outside demo mode and the body size limit, as plain ASGI so client disconnects still
reach the stream."""
from __future__ import annotations

import base64
import binascii
import hmac
import logging
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException

from ..config import settings
from . import problems

log = logging.getLogger("understory.api")

# The client is built by Vite, served from this origin and draws its map with MapLibre (blob workers).
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
           "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; child-src blob:; frame-src 'self'; "
           "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
HEADERS = {"content-security-policy": APP_CSP, "x-content-type-options": "nosniff",
           "referrer-policy": "no-referrer", "x-frame-options": "SAMEORIGIN"}


class TooLarge(HTTPException):
    """An HTTPException so that FastAPI's body parsing passes it on instead of turning it into a 400."""

    def __init__(self):
        super().__init__(413, "PAYLOAD_TOO_LARGE")


def too_large():
    return problems.response(413, "PAYLOAD_TOO_LARGE", "The request is too large",
                             f"the limit is {settings().max_upload_mb} MB")


def signed_in(headers: Headers) -> bool:
    """The reviewer token, as X-Reviewer-Token or as the password of HTTP Basic, which a browser also sends with
    images and live streams. Nobody is signed in while no token is configured."""
    token = settings().reviewer_token
    expected = token.get_secret_value().encode() if token else b""
    given = headers.get("x-reviewer-token", "").encode()
    scheme, _, value = headers.get("authorization", "").partition(" ")
    if not given and scheme.lower() == "basic":
        try:
            given = base64.b64decode(value, validate=True).partition(b":")[2]
        except (binascii.Error, ValueError):
            pass
    return bool(expected) and hmac.compare_digest(given, expected)


def refusal(scope):
    """Why this request may not pass, as a response; None when it may."""
    headers = Headers(scope=scope)
    # Browsers send Origin with every write; Sec-Fetch-Site only over https and on localhost.
    origin = headers.get("origin")
    foreign = headers.get("sec-fetch-site") == "cross-site" or origin and urlsplit(origin).netloc != headers.get("host")
    if scope["method"] not in ("GET", "HEAD", "OPTIONS") and foreign:
        return problems.response(403, "CROSS_SITE", "Another site may not send this request")
    if settings().demo_mode or scope["path"] == "/api/healthz" or signed_in(headers):
        return None
    return problems.response(401, "SIGN_IN_REQUIRED", "Sign in with the reviewer token as the password",
                             None if settings().reviewer_token else "no REVIEWER_TOKEN is configured on the server",
                             headers={"WWW-Authenticate": 'Basic realm="Understory", charset="UTF-8"'})


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit, seen, started = settings().max_upload_mb * 1024 * 1024, 0, False

        async def limited():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    raise TooLarge()
            return message

        async def headed(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                present = {k.lower() for k, _ in message["headers"]}
                extra = [(k.encode(), v.encode()) for k, v in HEADERS.items() if k.encode() not in present]
                message = {**message, "headers": [*message["headers"], *extra]}
            await send(message)

        if refused := refusal(scope):
            return await refused(scope, receive, headed)
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await too_large()(scope, receive, headed)
        try:
            await self.app(scope, limited, headed)
        except Exception:  # noqa: BLE001 - the last line of defence: log it, show no trace
            if started:
                raise
            log.exception("unhandled error on %s %s", scope["method"], scope["path"])
            await problems.response(500, "INTERNAL_ERROR", "Something went wrong on the server")(scope, receive, headed)
