"""Protected ``/findings`` routes for listing, summarizing, inspecting, and ignoring findings."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Query, Request

from aiscp.core.db import DbSession
from aiscp.core.errors import request_id_for
from aiscp.core.routing import protected_router
from aiscp.findings.models import FindingStatus, Severity
from aiscp.findings.schemas import (
    FindingDetailOut,
    FindingListOut,
    FindingSummaryOut,
    IgnoreFindingIn,
    UnignoreFindingIn,
)
from aiscp.findings.service import FindingFilters, FindingService
from aiscp.identity.dependencies import CurrentScope

router = protected_router(prefix="/findings", tags=["findings"])


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


@router.get("", response_model=FindingListOut)
def list_findings(
    db: DbSession,
    scope: CurrentScope,
    repository_id: uuid.UUID | None = None,
    severity: Annotated[list[Severity] | None, Query()] = None,
    status: Annotated[list[FindingStatus] | None, Query()] = None,
    rule_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9:_-]{1,64}$")] = None,
    scanner: Annotated[str | None, Query(max_length=64)] = None,
    new_in_scan: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> FindingListOut:
    """List tenant-scoped findings matching optional filter criteria."""
    filters = FindingFilters(
        repository_id=repository_id,
        severities=tuple(s.value for s in (severity or ())),
        statuses=tuple(st.value for st in (status or ())),
        rule_id=rule_id,
        scanner=scanner,
        new_in_scan=new_in_scan,
    )
    return FindingService(db).list(scope, filters, page=page, page_size=page_size)


@router.get("/summary", response_model=FindingSummaryOut)
def get_findings_summary(
    db: DbSession,
    scope: CurrentScope,
) -> FindingSummaryOut:
    """Return live open finding severities and status totals for the dashboard."""
    return FindingService(db).summary(scope)


@router.get("/{finding_id}", response_model=FindingDetailOut)
def get_finding(
    finding_id: uuid.UUID,
    db: DbSession,
    scope: CurrentScope,
) -> FindingDetailOut:
    """Fetch full details, redacted evidence, and lifecycle history for one finding."""
    return FindingService(db).get(scope, finding_id)


@router.post("/{finding_id}/ignore", response_model=FindingDetailOut)
def ignore_finding(
    finding_id: uuid.UUID,
    body: IgnoreFindingIn,
    db: DbSession,
    scope: CurrentScope,
    request_id: RequestId,
) -> FindingDetailOut:
    """Mark a finding ignored with an operator-supplied reason."""
    return FindingService(db).ignore(scope, finding_id, reason=body.reason, request_id=request_id)


@router.post("/{finding_id}/unignore", response_model=FindingDetailOut)
def unignore_finding(
    finding_id: uuid.UUID,
    db: DbSession,
    scope: CurrentScope,
    request_id: RequestId,
    body: UnignoreFindingIn | None = None,
) -> FindingDetailOut:
    """Restore an ignored finding to its previous lifecycle status."""
    return FindingService(db).unignore(
        scope,
        finding_id,
        reason=body.reason if body is not None else None,
        request_id=request_id,
    )
