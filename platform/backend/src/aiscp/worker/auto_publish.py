"""Automatic accept + PR publish for remediation proposals (quicks 261209-u41, 261210-0z1).

Runs in the worker. Every decision is deterministic platform policy, never the model's:

* A proposal that passes ``checks_allow_auto_publish`` is accepted (with no human actor) and its
  PR is opened. Merging or closing that PR is the operator's only decision.
* A proposal with a FAILED check is never pushed to GitHub. It is superseded by a fresh queued
  attempt, within the per-finding attempt cap.
* A failed publish is retried with exponential backoff. The retry state lives on the
  remediation row, so it survives restarts. A conflict (e.g. the scanned lines changed on the
  default branch) or a missing repository/file stops retrying at once.

``sweep_auto_publish`` runs from the idle worker loop. It picks up what the inline call after a
proposal missed: proposals stored before the policy existed, and publishes that failed. It never
touches a fix that already has a PR row, so a PR the operator closed is never reopened.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final

import structlog
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.errors import AppError, ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding, FindingStatus
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.lifecycle import RemediationLifecycle
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.remediation.publish import PullRequestService
from aiscp.remediation.schemas import checks_allow_auto_publish, checks_have_failure
from aiscp.remediation.service import RemediationService

_log = structlog.get_logger(__name__)

# The platform acts with no human actor; the scope's user id is never recorded as an actor.
_SYSTEM_USER: Final = uuid.UUID(int=0)
_BACKOFF_BASE_SECONDS: Final = 60
_BACKOFF_MAX_SECONDS: Final = 3600
_SWEEP_LIMIT: Final = 20
_OPEN_FINDING: Final = (FindingStatus.OPEN.value, FindingStatus.REOPENED.value)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AutoOutcome(StrEnum):
    PUBLISHED = "published"
    REQUEUED = "requeued"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class SweepResult:
    published: int = 0
    requeued: int = 0
    failed: int = 0


def _error_code(exc: AppError) -> tuple[str, bool]:
    """(fixed error code, retryable). Codes are stored and logged; messages never are."""
    if isinstance(exc, ConflictError):
        return "conflict", False
    if isinstance(exc, NotFoundError):
        return "not_found", False
    if exc.status == 400:
        return "github_token", True  # missing or undecryptable token: the operator can fix it
    return "provider_error", True


def _record_failure(
    session: Session,
    *,
    remediation_id: uuid.UUID,
    code: str,
    retryable: bool,
    settings: Settings,
    now: datetime,
) -> None:
    remediation = session.scalar(
        select(Remediation).where(Remediation.id == remediation_id).with_for_update()
    )
    if remediation is None:
        return
    remediation.auto_publish_attempts += 1
    remediation.auto_publish_error = code
    attempts = remediation.auto_publish_attempts
    if retryable and attempts < settings.remediation_auto_publish_max_attempts:
        delay = min(_BACKOFF_BASE_SECONDS * 2 ** (attempts - 1), _BACKOFF_MAX_SECONDS)
        remediation.auto_publish_next_at = now + timedelta(seconds=delay)
    else:
        remediation.auto_publish_next_at = None  # exhausted or permanent: stop retrying


def _publish(
    *,
    settings: Settings,
    session_factory: Callable[[], Session],
    scope: Scope,
    remediation_id: uuid.UUID,
    client_factory: Callable[[], GitHubPullClient],
    now: datetime,
) -> bool:
    with session_factory() as session:
        try:
            PullRequestService(session, settings, client_factory()).publish(
                scope, remediation_id, request_id=None, system_actor=True
            )
            remediation = session.get(Remediation, remediation_id)
            if remediation is not None:
                remediation.auto_publish_error = None
                remediation.auto_publish_next_at = None
            session.commit()
        except AppError as exc:
            session.rollback()
            code, retryable = _error_code(exc)
            _record_failure(
                session,
                remediation_id=remediation_id,
                code=code,
                retryable=retryable,
                settings=settings,
                now=now,
            )
            session.commit()
            _log.warning(
                "remediation.auto_publish.failed",
                remediation_id=str(remediation_id),
                status=exc.status,
                error_code=code,
                retryable=retryable,
            )
            return False
    _log.info("remediation.auto_publish.opened", remediation_id=str(remediation_id))
    return True


def auto_accept_and_publish(
    *,
    settings: Settings,
    session_factory: Callable[[], Session],
    scope: Scope,
    remediation_id: uuid.UUID,
    client_factory: Callable[[], GitHubPullClient] = GitHubPullClient,
    clock: Callable[[], datetime] = _utcnow,
) -> AutoOutcome:
    """Act on a stored proposal: accept + open its PR, or replace it when a check FAILED."""
    if not settings.remediation_auto_publish:
        return AutoOutcome.SKIPPED
    now = clock()
    with session_factory() as session:
        remediation = session.scalar(
            select(Remediation)
            .where(
                Remediation.id == remediation_id,
                Remediation.organization_id == scope.organization_id,
            )
            .with_for_update()
        )
        if remediation is None or remediation.status != RemediationState.PROPOSED.value:
            return AutoOutcome.SKIPPED
        if not checks_allow_auto_publish(remediation.checks):
            if checks_have_failure(remediation.checks):
                requeued = RemediationService(session, settings).requeue_failed_proposal(
                    scope.organization_id, remediation_id
                )
                if requeued is not None:
                    session.commit()
                    _log.info(
                        "remediation.auto_publish.requeued_failed_checks",
                        remediation_id=str(remediation_id),
                        new_remediation_id=str(requeued.id),
                    )
                    return AutoOutcome.REQUEUED
            # Not proven and not replaceable (cap reached, ...): never pushed. Mark it so the
            # sweep stops picking it up; it stays proposed for the operator to dismiss.
            remediation.auto_publish_attempts += 1
            remediation.auto_publish_error = "checks_not_proven"
            remediation.auto_publish_next_at = None
            session.commit()
            return AutoOutcome.SKIPPED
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

    published = _publish(
        settings=settings,
        session_factory=session_factory,
        scope=scope,
        remediation_id=remediation_id,
        client_factory=client_factory,
        now=now,
    )
    return AutoOutcome.PUBLISHED if published else AutoOutcome.FAILED


def sweep_auto_publish(
    *,
    settings: Settings,
    session_factory: Callable[[], Session],
    client_factory: Callable[[], GitHubPullClient] = GitHubPullClient,
    clock: Callable[[], datetime] = _utcnow,
    limit: int = _SWEEP_LIMIT,
) -> SweepResult:
    """Publish what the inline auto-publish missed. Bounded per call; never raises AppError."""
    if not settings.remediation_auto_publish:
        return SweepResult()
    now = clock()
    due = or_(
        Remediation.auto_publish_attempts == 0,
        and_(
            Remediation.auto_publish_next_at.is_not(None),
            Remediation.auto_publish_next_at <= now,
        ),
    )
    open_finding = (
        select(Finding.id)
        .where(
            Finding.id == Remediation.finding_id,
            Finding.organization_id == Remediation.organization_id,
            Finding.status.in_(_OPEN_FINDING),
        )
        .exists()
    )
    has_pr = (
        select(RemediationPullRequest.id)
        .where(RemediationPullRequest.remediation_id == Remediation.id)
        .exists()
    )
    with session_factory() as session:
        proposals = session.execute(
            select(Remediation.id, Remediation.organization_id)
            .where(Remediation.status == RemediationState.PROPOSED.value, due, open_finding)
            .order_by(Remediation.created_at)
            .limit(limit)
        ).all()
        accepted = session.execute(
            select(Remediation.id, Remediation.organization_id)
            .where(
                Remediation.status == RemediationState.ACCEPTED.value,
                ~has_pr,
                due,
                open_finding,
            )
            .order_by(Remediation.created_at)
            .limit(limit)
        ).all()

    published = requeued = failed = 0
    for remediation_id, org_id in proposals:
        outcome = auto_accept_and_publish(
            settings=settings,
            session_factory=session_factory,
            scope=Scope(organization_id=org_id, user_id=_SYSTEM_USER),
            remediation_id=remediation_id,
            client_factory=client_factory,
            clock=clock,
        )
        published += outcome is AutoOutcome.PUBLISHED
        requeued += outcome is AutoOutcome.REQUEUED
        failed += outcome is AutoOutcome.FAILED
    for remediation_id, org_id in accepted:
        ok = _publish(
            settings=settings,
            session_factory=session_factory,
            scope=Scope(organization_id=org_id, user_id=_SYSTEM_USER),
            remediation_id=remediation_id,
            client_factory=client_factory,
            now=now,
        )
        published += ok
        failed += not ok
    result = SweepResult(published=published, requeued=requeued, failed=failed)
    if result != SweepResult():
        _log.info(
            "remediation.auto_publish.sweep",
            published=published,
            requeued=requeued,
            failed=failed,
        )
    return result
