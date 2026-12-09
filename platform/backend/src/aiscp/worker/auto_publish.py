"""Auto-accept a statically proven proposal and open its PR (quick 261209-u41).

Runs in the worker after a proposal is stored. The decision is deterministic platform policy,
never the model's: no check FAILED, and patch guards plus the static re-scan PASSED (see
``checks_allow_auto_publish``). The PR is opened by the platform, but
merging always needs an operator click (``PullRequestService.merge``). Any publish failure is
logged with a fixed event; the fix stays accepted, and the operator can press
"Create pull request" to retry.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.errors import AppError
from aiscp.core.scope import Scope
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.lifecycle import RemediationLifecycle
from aiscp.remediation.models import Remediation
from aiscp.remediation.publish import PullRequestService
from aiscp.remediation.schemas import checks_allow_auto_publish

_log = structlog.get_logger(__name__)


def auto_accept_and_publish(
    *,
    settings: Settings,
    session_factory: Callable[[], Session],
    scope: Scope,
    remediation_id: uuid.UUID,
    client_factory: Callable[[], GitHubPullClient] = GitHubPullClient,
) -> bool:
    """Returns True when a PR was opened (or already existed) for the remediation."""
    if not settings.remediation_auto_publish:
        return False
    with session_factory() as session:
        remediation = session.scalar(
            select(Remediation)
            .where(
                Remediation.id == remediation_id,
                Remediation.organization_id == scope.organization_id,
            )
            .with_for_update()
        )
        if (
            remediation is None
            or remediation.status != RemediationState.PROPOSED.value
            or not checks_allow_auto_publish(remediation.checks)
        ):
            return False
        RemediationLifecycle().auto_accept(remediation)
        AuditService(session).record(
            organization_id=scope.organization_id,  # no human actor
            action=AuditAction.REMEDIATION_ACCEPTED,
            actor_user_id=None,
            target_type="remediation",
            target_id=str(remediation.id),
            metadata={
                "remediation_id": str(remediation.id),
                "finding_id": str(remediation.finding_id),
                "auto": True,
                "policy": "required_static_checks_passed",
            },
        )
        session.commit()

    with session_factory() as session:
        try:
            PullRequestService(session, settings, client_factory()).publish(
                scope, remediation_id, request_id=None, system_actor=True
            )
            session.commit()
        except AppError as exc:
            session.rollback()
            _log.warning(
                "remediation.auto_publish.failed",
                remediation_id=str(remediation_id),
                status=exc.status,
                error_class=type(exc).__name__,
            )
            return False
    _log.info("remediation.auto_publish.opened", remediation_id=str(remediation_id))
    return True
