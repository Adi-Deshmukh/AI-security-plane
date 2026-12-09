"""Pure ASGI middleware: request context and host checking (D-11, T-01-08, T-01-09).

Pure ASGI (not ``BaseHTTPMiddleware``) so streaming responses (SSE, later) are not buffered and
contextvars propagate to the endpoint.
"""

import re
import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Final

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aiscp.core.errors import internal_error_response, problem_response
from aiscp.core.logging import get_logger

REQUEST_ID_HEADER: Final = "X-Request-ID"
_REQUEST_ID_PATTERN: Final = re.compile(r"[A-Za-z0-9-]{8,64}")

_log = get_logger("aiscp.request")


def _request_id_from(scope: Scope) -> str:
    incoming = Headers(scope=scope).get(REQUEST_ID_HEADER)
    if incoming is not None and _REQUEST_ID_PATTERN.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


class RequestContextMiddleware:
    """Assign a request ID, bind log context, stamp ``X-Request-ID`` and log completion.

    Must be the outermost application middleware so every response (including host/origin
    rejections and unhandled-error 500s) carries the request ID. Never logs query strings,
    headers or bodies.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id_from(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id, method=scope["method"], path=scope["path"]
        )
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            _log.exception("unhandled_error")
            if response_started:
                raise
            await internal_error_response(request_id)(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            _log.info("request_completed", status=status, duration_ms=duration_ms)
            structlog.contextvars.clear_contextvars()


def _host_matches(host: str, pattern: str) -> bool:
    if pattern == "*":
        return True
    if pattern.startswith("*."):
        return host.endswith(pattern[1:])
    return host == pattern


def _host_without_port(raw: str) -> str:
    raw = raw.strip().lower()
    if raw.startswith("["):  # [IPv6]:port
        return raw.split("]", 1)[0] + "]"
    return raw.split(":", 1)[0]


class TrustedHostProblemMiddleware:
    """Reject requests whose Host header is not allowed with a 400 problem document."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hosts: Sequence[str],
        path_scoped_hosts: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        """``path_scoped_hosts``: exact host -> the only exact paths that host may reach."""
        self.app = app
        self.allowed_hosts = [host.lower() for host in allowed_hosts]
        self.path_scoped_hosts = {
            host.lower(): paths for host, paths in (path_scoped_hosts or {}).items()
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        host = _host_without_port(Headers(scope=scope).get("host", ""))
        if host and any(_host_matches(host, pattern) for pattern in self.allowed_hosts):
            await self.app(scope, receive, send)
            return
        if host and scope.get("path") in self.path_scoped_hosts.get(host, frozenset()):
            await self.app(scope, receive, send)
            return
        _log.warning("host_rejected")
        request_id = scope.get("state", {}).get("request_id") or uuid.uuid4().hex
        response = problem_response(
            400, "Bad Request", "Invalid host header.", "bad-request", request_id
        )
        await response(scope, receive, send)
