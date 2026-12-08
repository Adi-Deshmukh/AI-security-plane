"""``/health/live`` and ``/health/ready`` (public, D-12)."""

from typing import Annotated

from fastapi import Depends, Request, Response
from sqlalchemy import Engine

from aiscp.core.config import Settings
from aiscp.core.db import get_engine
from aiscp.core.routing import public_router
from aiscp.health.service import HealthLive, HealthReady, readiness

router = public_router(prefix="/health", tags=["health"])


def health_engine(request: Request) -> Engine:
    """The application engine for the app's own settings."""
    settings: Settings = request.app.state.settings
    return get_engine(settings)


@router.get("/live", response_model=HealthLive)
def live() -> HealthLive:
    """Process is up. Touches nothing else."""
    return HealthLive()


@router.get(
    "/ready",
    response_model=HealthReady,
    responses={503: {"model": HealthReady, "description": "Not ready"}},
)
def ready(response: Response, engine: Annotated[Engine, Depends(health_engine)]) -> HealthReady:
    """Database reachable and migrations at head; 503 with the same shape otherwise."""
    report = readiness(engine)
    if report.status != "ready":
        response.status_code = 503
    return report
