"""RFC 9457 problem details (D-10, T-01-05, T-01-07).

Every error response is ``application/problem+json`` with ``type``, ``title``, ``status``,
``detail`` and ``request_id``. Validation errors add ``errors: [{loc, msg}]`` and never echo the
submitted input. Unhandled exceptions become a generic 500; the exception is only logged
(through the redacting log pipeline).
"""

import uuid
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, Final

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from aiscp.core.logging import get_logger

PROBLEM_MEDIA_TYPE: Final = "application/problem+json"
PROBLEM_TYPE_PREFIX: Final = "urn:aiscp:problem:"
GENERIC_500_DETAIL: Final = "An unexpected error occurred."
CONFLICT_DETAIL: Final = "The resource was changed by a concurrent request. Retry the request."
_STANDARD_PROBLEM_KEYS: Final = frozenset({"type", "title", "status", "detail", "request_id"})

_log = get_logger("aiscp.errors")


class AppError(Exception):
    """Base class for errors that map to a problem document. ``detail`` is shown to clients."""

    status: int = 500
    type_slug: str = "internal-error"
    title: str = "Internal Server Error"

    def __init__(
        self,
        detail: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ):
        """``extra`` adds non-secret members to the problem document (never standard keys)."""
        self.detail = detail if detail is not None else self.title
        self.headers: dict[str, str] = dict(headers or {})
        self.extra: dict[str, Any] = dict(extra or {})
        if self.extra.keys() & _STANDARD_PROBLEM_KEYS:
            raise ValueError("extra must not override standard problem members")
        super().__init__(self.detail)


class BadRequestError(AppError):
    status = 400
    type_slug = "bad-request"
    title = "Bad Request"


class UnauthorizedError(AppError):
    status = 401
    type_slug = "unauthorized"
    title = "Authentication required"


class ForbiddenError(AppError):
    status = 403
    type_slug = "forbidden"
    title = "Forbidden"


class NotFoundError(AppError):
    status = 404
    type_slug = "not-found"
    title = "Not Found"


class ConflictError(AppError):
    status = 409
    type_slug = "conflict"
    title = "Conflict"


class BadGatewayError(AppError):
    status = 502
    type_slug = "bad-gateway"
    title = "Bad Gateway"


class TooManyRequestsError(AppError):
    status = 429
    type_slug = "too-many-requests"
    title = "Too Many Requests"

    def __init__(
        self,
        detail: str | None = None,
        *,
        retry_after_seconds: int | None = None,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ):
        merged = dict(headers or {})
        if retry_after_seconds is not None:
            if retry_after_seconds < 0:
                raise ValueError("retry_after_seconds must not be negative")
            merged["Retry-After"] = str(retry_after_seconds)
        super().__init__(detail, headers=merged, extra=extra)


def request_id_for(request: Request) -> str:
    """The request ID set by RequestContextMiddleware (or a fresh one if it is absent)."""
    value = request.scope.get("state", {}).get("request_id")
    if isinstance(value, str):
        return value
    bound = structlog.contextvars.get_contextvars().get("request_id")
    return bound if isinstance(bound, str) else uuid.uuid4().hex


def problem_response(
    status: int,
    title: str,
    detail: str,
    type_slug: str,
    request_id: str,
    extra: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": PROBLEM_TYPE_PREFIX + type_slug,
        "title": title,
        "status": status,
        "detail": detail,
        "request_id": request_id,
    }
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, headers=headers, media_type=PROBLEM_MEDIA_TYPE)


def _slug_for(status: int) -> tuple[str, str]:
    try:
        phrase = HTTPStatus(status).phrase
    except ValueError:
        phrase = "Error"
    return phrase.lower().replace(" ", "-").replace("'", ""), phrase


def internal_error_response(request_id: str) -> JSONResponse:
    return problem_response(
        500, "Internal Server Error", GENERIC_500_DETAIL, "internal-error", request_id
    )


async def _handle_app_error(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, AppError):
        return await _handle_unhandled(request, exc)
    _log.info("app_error", status=exc.status, type_slug=exc.type_slug)
    return problem_response(
        exc.status,
        exc.title,
        exc.detail,
        exc.type_slug,
        request_id_for(request),
        exc.extra or None,
        exc.headers,
    )


async def _handle_http_exception(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, StarletteHTTPException):
        return await _handle_unhandled(request, exc)
    slug, title = _slug_for(exc.status_code)
    # Server-side HTTPExceptions get the reason phrase only, never their (possibly internal) text.
    detail = exc.detail if exc.status_code < 500 and isinstance(exc.detail, str) else title
    return problem_response(
        exc.status_code, title, detail, slug, request_id_for(request), None, exc.headers
    )


def _safe_loc(error: Mapping[str, Any]) -> list[Any]:
    """The error location, minus any element that was taken from the client's input.

    For ``extra_forbidden`` the last ``loc`` element is the unexpected key itself, which is
    client-supplied text (a user can paste a secret as a key). It is reported at the parent
    location instead, so a problem document never echoes request content.
    """
    loc = list(error.get("loc", ()))
    if error.get("type") == "extra_forbidden" and loc:
        loc = loc[:-1]
    return loc


async def _handle_validation_error(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RequestValidationError):
        return await _handle_unhandled(request, exc)
    errors = [{"loc": _safe_loc(err), "msg": str(err.get("msg", ""))} for err in exc.errors()]
    return problem_response(
        422,
        "Validation Failed",
        "The request was not valid.",
        "validation-error",
        request_id_for(request),
        {"errors": errors},
    )


async def _handle_integrity_error(request: Request, exc: Exception) -> Response:
    """A unique violation is a lost race between concurrent first-time writes: answer 409.

    Every other integrity error is a bug and becomes a generic 500. Neither path renders
    ``str(exc)``, which contains the statement parameters (possibly ciphertext or secrets).
    """
    if not isinstance(exc, IntegrityError) or not isinstance(exc.orig, UniqueViolation):
        return await _handle_unhandled(request, exc)
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    _log.warning("unique_violation", constraint=constraint)
    return problem_response(
        409, ConflictError.title, CONFLICT_DETAIL, ConflictError.type_slug, request_id_for(request)
    )


async def _handle_unhandled(request: Request, exc: Exception) -> Response:
    request_id = request_id_for(request)
    _log.error("unhandled_error", request_id=request_id, exc_info=exc)
    return internal_error_response(request_id)


def install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(IntegrityError, _handle_integrity_error)
    app.add_exception_handler(Exception, _handle_unhandled)
