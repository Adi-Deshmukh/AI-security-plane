"""Security response headers for the API (ASVS L1 V14.4, T-01-37).

Pure ASGI: it only edits the ``http.response.start`` message, so streaming responses are not
buffered. Every ``/api/`` response gets ``X-Content-Type-Options: nosniff``; responses under
``/api/v1/auth`` and ``/api/v1/settings`` additionally get ``Cache-Control: no-store`` so
session, CSRF and credential-status responses are never cached.
"""

from typing import Final

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

API_PATH_PREFIX: Final = "/api/"
NO_STORE_PREFIXES: Final = (
    "/api/v1/auth",
    "/api/v1/settings",
    "/api/v1/repositories",
    "/api/v1/scans",
    "/api/v1/findings",
)


def is_no_store_path(path: str) -> bool:
    """True for a no-store prefix itself or any path below it (segment-aware)."""
    return any(path == prefix or path.startswith(prefix + "/") for prefix in NO_STORE_PREFIXES)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(API_PATH_PREFIX):
            await self.app(scope, receive, send)
            return
        no_store = is_no_store_path(scope["path"])

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                if no_store:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)
