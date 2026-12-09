"""Origin allow-list for unsafe API requests (D-16, T-01-30, T-01-31).

Pure ASGI middleware. For POST/PUT/PATCH/DELETE on ``/api/`` paths the request's origin is taken
from ``Origin``; only when that header is absent (or empty) is it derived from ``Referer``. A
request whose origin is missing or not in the allow-list is rejected with a 403 problem document
before routing, so this also protects the login endpoint against login CSRF.
"""

import uuid
from collections.abc import Sequence
from typing import Final
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from aiscp.core.errors import problem_response
from aiscp.core.logging import get_logger

UNSAFE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
API_PATH_PREFIX: Final = "/api/"
ORIGIN_REJECTED_DETAIL: Final = "Request origin is not allowed."

_log = get_logger("aiscp.origin")


def origin_from_referer(referer: str) -> str | None:
    """``scheme://host[:port]`` of an http(s) Referer, or None when it has no usable origin."""
    try:
        parts = urlsplit(referer.strip())
        _ = parts.port  # validates the port
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return None
    if "@" in parts.netloc:
        return None
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def request_origin(headers: Headers) -> str | None:
    origin = headers.get("origin", "").strip()
    if origin:
        return origin.lower()
    referer = headers.get("referer", "")
    return origin_from_referer(referer) if referer else None


class OriginCheckMiddleware:
    """Reject unsafe ``/api/`` requests whose Origin (or Referer) is not allow-listed."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_origins: Sequence[str],
        exempt_paths: frozenset[str] = frozenset(),
    ) -> None:
        """``exempt_paths``: exact paths authenticated by a bearer token, never by a cookie
        (so not CSRF-able); non-browser callers such as GitHub Actions send no Origin."""
        self.app = app
        self.allowed_origins = frozenset(
            origin.strip().rstrip("/").lower() for origin in allowed_origins
        )
        self.exempt_paths = exempt_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in UNSAFE_METHODS
            or not scope["path"].startswith(API_PATH_PREFIX)
            or scope["path"] in self.exempt_paths
        ):
            await self.app(scope, receive, send)
            return
        origin = request_origin(Headers(scope=scope))
        if origin is not None and origin in self.allowed_origins:
            await self.app(scope, receive, send)
            return
        # The rejected origin is attacker-controlled; it is not logged.
        _log.warning("origin_rejected", origin_present=origin is not None)
        request_id = scope.get("state", {}).get("request_id") or uuid.uuid4().hex
        response = problem_response(
            403, "Forbidden", ORIGIN_REJECTED_DETAIL, "origin-rejected", request_id
        )
        await response(scope, receive, send)
