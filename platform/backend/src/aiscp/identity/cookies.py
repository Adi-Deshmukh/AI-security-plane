"""The session cookie: one place that sets and clears it with identical attributes (D-15).

Clearing must repeat the path/Secure/HttpOnly/SameSite attributes the cookie was set with, or the
browser keeps the original. Every 401 from ``require_session`` clears it too (review FE-CR-01): a
dead cookie left in the browser makes the frontend's optimistic "cookie present" redirect bounce
the user away from the login form.
"""

from datetime import timedelta
from typing import Final

from fastapi import Response

from aiscp.core.config import Settings

SESSION_COOKIE_PATH: Final = "/"
SESSION_COOKIE_SAMESITE: Final = "lax"


def set_session_cookie(response: Response, settings: Settings, raw_token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        raw_token,
        max_age=int(timedelta(days=settings.session_absolute_days).total_seconds()),
        path=SESSION_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=SESSION_COOKIE_SAMESITE,
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.session_cookie_name,
        path=SESSION_COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=SESSION_COOKIE_SAMESITE,
    )


def session_cookie_clearing_headers(settings: Settings) -> dict[str, str]:
    """``Set-Cookie`` header that clears the session cookie, for attaching to an error response."""
    scratch = Response()
    clear_session_cookie(scratch, settings)
    return {"set-cookie": scratch.headers["set-cookie"]}
