"""Router factories: the only way API routers are created (D-18, T-01-32).

``public_router`` is for the handful of endpoints reachable without a session (health and
login). Every new public route must also be added to the ``PUBLIC`` set in
``tests/api/test_route_security.py``, which proves every other ``/api`` route answers 401
without a session.
"""

from typing import Any

from fastapi import APIRouter


def public_router(**kwargs: Any) -> APIRouter:
    """A router with no authentication dependency. Use sparingly."""
    return APIRouter(**kwargs)
