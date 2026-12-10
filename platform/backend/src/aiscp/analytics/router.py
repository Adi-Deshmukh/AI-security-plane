"""Protected ``/analytics`` routes: one read-only, tenant-scoped aggregate."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import Query
from fastapi.exceptions import RequestValidationError

from aiscp.analytics.schemas import AnalyticsOverviewOut
from aiscp.analytics.service import AnalyticsService
from aiscp.core.db import DbSession
from aiscp.core.routing import protected_router
from aiscp.identity.dependencies import CurrentScope

router = protected_router(prefix="/analytics", tags=["analytics"])

ALLOWED_DAYS: Final = (30, 90, 180)


@router.get("/overview", response_model=AnalyticsOverviewOut)
def get_overview(
    db: DbSession,
    scope: CurrentScope,
    days: Annotated[int, Query(description="Range in UTC days: 30, 90 or 180.")] = 90,
) -> AnalyticsOverviewOut:
    """Scanner activity and output for the last ``days`` UTC days, plus current hotspots."""
    # FastAPI does not coerce the query string "30" into Literal[30], so the allowed set is
    # checked here and reported through the app's standard 422 validation problem.
    if days not in ALLOWED_DAYS:
        raise RequestValidationError(
            [
                {
                    "type": "literal_error",
                    "loc": ("query", "days"),
                    "msg": "Input should be 30, 90 or 180",
                    "input": days,
                }
            ]
        )
    return AnalyticsService(db).overview(scope, days, datetime.now(UTC))
