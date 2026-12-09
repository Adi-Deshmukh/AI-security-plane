"""Protected remediation routes: request/regenerate a fix, read attempts, accept/dismiss.

Every route requires a session; unsafe methods also require the CSRF token (protected_router).
The routes only create requests and read results; they never call an LLM or touch git.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Request, Response, status

from aiscp.core.db import DbSession
from aiscp.core.errors import request_id_for
from aiscp.core.routing import protected_router
from aiscp.identity.dependencies import AppSettings, CurrentScope
from aiscp.remediation.schemas import RemediationListOut, RemediationOut
from aiscp.remediation.service import RemediationService

router = protected_router(tags=["remediations"])


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


@router.get("/findings/{finding_id}/remediations", response_model=RemediationListOut)
def list_remediations(
    finding_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
) -> RemediationListOut:
    """Current attempt, older attempts (newest first) and the per-finding attempt budget."""
    return RemediationService(db, settings).list_for_finding(scope, finding_id)


@router.post("/findings/{finding_id}/remediations", response_model=RemediationOut)
def request_remediation(
    finding_id: uuid.UUID,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> RemediationOut:
    """Queue an AI fix attempt (201) or return the attempt already in progress (200)."""
    result = RemediationService(db, settings).request(scope, finding_id, request_id=request_id)
    response.status_code = status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    return RemediationOut.from_model(result.remediation)


@router.get("/remediations/{remediation_id}", response_model=RemediationOut)
def get_remediation(
    remediation_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
) -> RemediationOut:
    """One remediation attempt."""
    return RemediationOut.from_model(RemediationService(db, settings).get(scope, remediation_id))


@router.post("/remediations/{remediation_id}/accept", response_model=RemediationOut)
def accept_remediation(
    remediation_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> RemediationOut:
    """Accept the current proposal when no static check failed; the finding stays open."""
    remediation = RemediationService(db, settings).accept(
        scope, remediation_id, request_id=request_id
    )
    return RemediationOut.from_model(remediation)


@router.post("/remediations/{remediation_id}/dismiss", response_model=RemediationOut)
def dismiss_remediation(
    remediation_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> RemediationOut:
    """Dismiss a proposal (the operator-facing "reject"; "Rejected" means a guard rejection)."""
    remediation = RemediationService(db, settings).dismiss(
        scope, remediation_id, request_id=request_id
    )
    return RemediationOut.from_model(remediation)
