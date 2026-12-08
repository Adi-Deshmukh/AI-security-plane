"""Router factories: the only way API routers are created (D-18, T-01-32).

``public_router`` is for the handful of endpoints reachable without a session (health and
login). Every new public route must also be added to the ``PUBLIC`` set in
``tests/api/test_route_security.py``, which proves every other ``/api`` route answers 401
without a session.
"""

from typing import Any

from fastapi import APIRouter, Depends


def public_router(**kwargs: Any) -> APIRouter:
    """A router with no authentication dependency. Use sparingly."""
    return APIRouter(**kwargs)


def protected_router(**kwargs: Any) -> APIRouter:
    """A router whose every route requires a session and (for unsafe methods) a CSRF token.

    Extra ``dependencies`` run after the session and CSRF checks.
    """
    # Imported here so aiscp.core does not import the identity domain at module load.
    from aiscp.identity.dependencies import require_csrf, require_session

    extra = list(kwargs.pop("dependencies", None) or [])
    return APIRouter(
        dependencies=[Depends(require_session), Depends(require_csrf), *extra], **kwargs
    )
