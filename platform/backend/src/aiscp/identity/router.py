"""``/auth`` routes: login (public), logout/me/csrf (protected) (D-15..D-17).

Login durability: ``get_db`` rolls the request transaction back when a handler raises, so the
login handler commits the failure counter, lockout state and audit rows explicitly before
raising 401/429. It is a single transaction on the request session; no second session or engine
is created (that would deadlock on the ``FOR UPDATE`` user-row lock).
"""

from typing import Final

from fastapi import Request, Response

from aiscp.core.db import DbSession
from aiscp.core.errors import TooManyRequestsError, UnauthorizedError
from aiscp.core.routing import protected_router, public_router
from aiscp.identity.cookies import clear_session_cookie, set_session_cookie
from aiscp.identity.dependencies import AppSettings, CurrentSession
from aiscp.identity.schemas import AuthState, CsrfTokenResponse, LoginRequest
from aiscp.identity.service import AuthService, LoginFailed, LoginLocked, LoginSuccess

INVALID_CREDENTIALS_DETAIL: Final = "Invalid email or password."
LOCKED_DETAIL: Final = "Too many failed login attempts. Try again later."

public = public_router(prefix="/auth", tags=["auth"])
protected = protected_router(prefix="/auth", tags=["auth"])


@public.post(
    "/login",
    response_model=AuthState,
    responses={401: {"description": "Invalid credentials"}, 429: {"description": "Locked"}},
)
def login(
    body: LoginRequest, response: Response, db: DbSession, settings: AppSettings
) -> AuthState:
    """Verify credentials and start a session (HttpOnly cookie + CSRF token in the body)."""
    service = AuthService(db, settings)
    outcome = service.authenticate(str(body.email), body.password.get_secret_value())
    match outcome:
        case LoginSuccess(user=user):
            issued = service.create_session(user)
            set_session_cookie(response, settings, issued.raw_token)
            return AuthState(email=user.email, csrf_token=issued.csrf_token)
        case LoginFailed():
            db.commit()
            raise UnauthorizedError(INVALID_CREDENTIALS_DETAIL)
        case LoginLocked(retry_after_seconds=retry_after):
            db.commit()
            raise TooManyRequestsError(LOCKED_DETAIL, retry_after_seconds=retry_after)


@protected.post("/logout", status_code=204, response_class=Response)
def logout(request: Request, db: DbSession, settings: AppSettings, _: CurrentSession) -> Response:
    """Delete the server-side session and clear the cookie.

    With a dead session ``require_session`` answers 401 and clears the cookie itself, so logout
    never leaves a stale cookie behind (review FE-CR-01).
    """
    token = request.cookies.get(settings.session_cookie_name, "")
    AuthService(db, settings).logout(token)
    response = Response(status_code=204)
    clear_session_cookie(response, settings)
    return response


@protected.get("/me", response_model=AuthState)
def me(auth: CurrentSession) -> AuthState:
    return AuthState(email=auth.user_email, csrf_token=auth.csrf_token)


@protected.get("/csrf", response_model=CsrfTokenResponse)
def csrf(auth: CurrentSession) -> CsrfTokenResponse:
    return CsrfTokenResponse(csrf_token=auth.csrf_token)
