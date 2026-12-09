"""Protected ``/scans`` and ``/repositories/{id}/scans`` routes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Query, Request, Response, status
from sqlalchemy import select

from aiscp.core.db import DbSession
from aiscp.core.errors import NotFoundError, request_id_for
from aiscp.core.routing import protected_router
from aiscp.identity.dependencies import AppSettings, CurrentScope
from aiscp.identity.models import Membership, User
from aiscp.repositories.repository import RepositoryRepository
from aiscp.scans.report import (
    ScanReportOut,
    build_report,
    load_scan_with_context,
    render_markdown,
    scan_to_out,
)
from aiscp.scans.schemas import (
    ScanDetailOut,
    ScanFileErrorOut,
    ScanListOut,
    ScanOut,
    ScanTriggerIn,
    ScanTriggerOut,
)
from aiscp.scans.service import ScanService

router = protected_router(tags=["scans"])


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


def _cancelled_emails_for_org(
    db: DbSession,
    *,
    organization_id: uuid.UUID,
    user_ids: set[uuid.UUID],
) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    stmt = (
        select(User.id, User.email)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.organization_id == organization_id,
            User.id.in_(user_ids),
        )
    )
    return {row[0]: row[1] for row in db.execute(stmt).all()}


@router.post("/repositories/{repository_id}/scans", response_model=ScanTriggerOut)
def trigger_scan(
    repository_id: uuid.UUID,
    body: ScanTriggerIn,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> ScanTriggerOut:
    """Queue a scan for ``repository_id`` or return the active in-progress scan (D-03)."""
    result = ScanService(db, settings).trigger(
        scope,
        repository_id,
        mode=body.mode,
        before_sha=body.before_sha,
        after_sha=body.after_sha,
        request_id=request_id,
    )
    response.status_code = status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    scan, full_name, cancelled_email = load_scan_with_context(db, scope, result.scan.id)
    return ScanTriggerOut(
        scan=scan_to_out(
            scan,
            repository_full_name=full_name,
            cancelled_by_email=cancelled_email,
        ),
        created=result.created,
    )


@router.get("/repositories/{repository_id}/scans", response_model=ScanListOut)
def list_repository_scans(
    repository_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    before: datetime | None = None,
) -> ScanListOut:
    """List scan history for ``repository_id`` in newest-first order."""
    repo = RepositoryRepository(db).get(scope.organization_id, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found.")
    scans = ScanService(db, settings).list_for_repository(
        scope,
        repository_id,
        limit=limit + 1,
        before=before,
    )
    has_more = len(scans) > limit
    page_rows = scans[:limit]
    cancelled_ids = {s.cancelled_by for s in page_rows if s.cancelled_by is not None}
    emails = _cancelled_emails_for_org(
        db, organization_id=scope.organization_id, user_ids=cancelled_ids
    )
    items = [
        scan_to_out(
            s,
            repository_full_name=repo.full_name,
            cancelled_by_email=emails.get(s.cancelled_by) if s.cancelled_by else None,
        )
        for s in page_rows
    ]
    next_before = page_rows[-1].created_at if has_more and page_rows else None
    return ScanListOut(items=items, next_before=next_before)


@router.get("/scans/{scan_id}", response_model=ScanDetailOut)
def get_scan(
    scan_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
) -> ScanDetailOut:
    """Fetch scan status, counts, and bounded persisted file errors."""
    scan, full_name, cancelled_email = load_scan_with_context(db, scope, scan_id)
    scan_out = scan_to_out(
        scan,
        repository_full_name=full_name,
        cancelled_by_email=cancelled_email,
    )
    errors = ScanService(db, settings).get_file_errors(scope, scan_id, limit=50)
    return ScanDetailOut(
        **scan_out.model_dump(),
        file_errors=[
            ScanFileErrorOut(file_path=e.file_path, code=e.code, message=e.message) for e in errors
        ],
    )


@router.post("/scans/{scan_id}/cancel", response_model=ScanOut)
def cancel_scan(
    scan_id: uuid.UUID,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> ScanOut:
    """Cancel a pending scan immediately (200) or signal a running scan (202)."""
    result = ScanService(db, settings).request_cancel(scope, scan_id, request_id=request_id)
    if result.outcome in ("cancel_requested", "already_requested"):
        response.status_code = status.HTTP_202_ACCEPTED
    else:
        response.status_code = status.HTTP_200_OK
    scan, full_name, cancelled_email = load_scan_with_context(db, scope, result.scan.id)
    return scan_to_out(
        scan,
        repository_full_name=full_name,
        cancelled_by_email=cancelled_email,
    )


@router.get("/scans/{scan_id}/report", response_model=ScanReportOut)
def get_scan_report(
    scan_id: uuid.UUID,
    db: DbSession,
    scope: CurrentScope,
    format: Annotated[Literal["json", "markdown"], Query()] = "json",
) -> ScanReportOut | Response:
    """Generate a JSON or sanitized Markdown report for ``scan_id`` from PostgreSQL."""
    report = build_report(db, scope, scan_id)
    if format == "markdown":
        body = render_markdown(report)
        return Response(
            content=body,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="aiscp-scan-{scan_id}.md"',
            },
        )
    return report
