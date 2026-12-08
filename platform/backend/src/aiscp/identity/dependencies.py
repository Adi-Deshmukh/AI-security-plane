"""Session and CSRF dependencies for protected routes (D-15, D-16, AUTH-08).

``require_session`` resolves the session cookie and stores the ``ResolvedSession`` on
``request.state.auth``; ``require_csrf`` then checks ``X-CSRF-Token`` on unsafe methods;
``get_scope`` exposes the tenant ``Scope`` to route handlers. Routers get the first two through
``aiscp.core.routing.protected_router`` and never add them by hand.
"""

from typing import Annotated, Final

from fastapi import Depends, Request

from aiscp.core.config import Settings
from aiscp.core.db import DbSession
from aiscp.core.errors import ForbiddenError, UnauthorizedError
from aiscp.core.scope import Scope
from aiscp.identity.cookies import session_cookie_clearing_headers
from aiscp.identity.service import AuthService, ResolvedSession
from aiscp.identity.tokens import csrf_matches

CSRF_HEADER: Final = "X-CSRF-Token"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_REJECTED_DETAIL: Final = "CSRF token missing or invalid."


def app_settings(request: Request) -> Settings:
    """The Settings the application was built with (never re-read from the environment)."""
    settings: Settings = request.app.state.settings
    return settings


def require_session(
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(app_settings)],
) -> ResolvedSession:
    """Resolve the session cookie or raise 401. Slides the idle expiry of a live session.

    Every 401 clears the session cookie (review FE-CR-01): a dead cookie left in the browser would
    otherwise keep the frontend's optimistic "cookie present" redirect away from the login form.
    """
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise UnauthorizedError(headers=session_cookie_clearing_headers(settings))
    resolved = AuthService(db, settings).resolve_session(token)
    if resolved is None:
        # Persist the deletion of an expired session before the error rolls the request back.
        db.commit()
        raise UnauthorizedError(headers=session_cookie_clearing_headers(settings))
    request.state.auth = resolved
    return resolved


def current_session(request: Request) -> ResolvedSession:
    auth = getattr(request.state, "auth", None)
    if not isinstance(auth, ResolvedSession):
        raise UnauthorizedError
    return auth


def require_csrf(request: Request) -> None:
    """For unsafe methods, require ``X-CSRF-Token`` to match the session's CSRF token."""
    if request.method in SAFE_METHODS:
        return
    auth = current_session(request)
    if not csrf_matches(auth.csrf_token, request.headers.get(CSRF_HEADER)):
        raise ForbiddenError(CSRF_REJECTED_DETAIL)


def get_scope(request: Request) -> Scope:
    """The tenant scope of the current session (401 when no session was resolved)."""
    return current_session(request).scope


CurrentSession = Annotated[ResolvedSession, Depends(current_session)]
CurrentScope = Annotated[Scope, Depends(get_scope)]
AppSettings = Annotated[Settings, Depends(app_settings)]
