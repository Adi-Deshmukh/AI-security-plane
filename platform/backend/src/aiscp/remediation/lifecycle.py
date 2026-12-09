"""Deterministic remediation state machine.

Worker methods (``start``, ``requeue``, ``propose``, ``reject``, ``fail``) and operator methods
(``accept``, ``dismiss``, ``supersede``) are separate so AI output, which only ever flows through
the worker, can never select an operator state. Each method sets exactly the columns the
``remediations`` CHECK constraints require for the target state.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Final

from aiscp.remediation.codes import (
    FAILED_REASON_CODES,
    REJECTED_REASON_CODES,
    RemediationReasonCode,
    RemediationState,
)
from aiscp.remediation.models import Remediation


class InvalidRemediationTransition(Exception):
    """Raised when an illegal remediation state transition is requested."""


ALLOWED_TRANSITIONS: Final[Mapping[RemediationState, frozenset[RemediationState]]] = {
    RemediationState.QUEUED: frozenset({RemediationState.RUNNING, RemediationState.FAILED}),
    RemediationState.RUNNING: frozenset(
        {
            RemediationState.PROPOSED,
            RemediationState.REJECTED,
            RemediationState.FAILED,
            RemediationState.QUEUED,
        }
    ),
    RemediationState.PROPOSED: frozenset(
        {RemediationState.ACCEPTED, RemediationState.DISMISSED, RemediationState.SUPERSEDED}
    ),
    RemediationState.REJECTED: frozenset(),
    RemediationState.FAILED: frozenset(),
    RemediationState.ACCEPTED: frozenset(),
    RemediationState.DISMISSED: frozenset(),
    RemediationState.SUPERSEDED: frozenset(),
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _clear_lease(remediation: Remediation) -> None:
    remediation.lease_owner = None
    remediation.lease_expires_at = None
    remediation.heartbeat_at = None


class RemediationLifecycle:
    """Enforces remediation state transitions in memory; callers own the session/commit."""

    def __init__(self, clock: Callable[[], datetime] = _utcnow) -> None:
        self._clock = clock

    def _check(self, remediation: Remediation, to: RemediationState) -> RemediationState:
        current = RemediationState(remediation.status)
        if to not in ALLOWED_TRANSITIONS[current]:
            raise InvalidRemediationTransition(
                f"Cannot transition remediation {remediation.id} from {current.value} "
                f"to {to.value}."
            )
        return current

    # -- worker transitions -------------------------------------------------------------------

    def start(self, remediation: Remediation) -> None:
        """queued -> running (lease fields are set by the claiming query)."""
        self._check(remediation, RemediationState.RUNNING)
        remediation.status = RemediationState.RUNNING.value
        if remediation.started_at is None:
            remediation.started_at = self._clock()

    def requeue(self, remediation: Remediation) -> None:
        """running -> queued after a lost lease; the attempt is retried by another worker."""
        self._check(remediation, RemediationState.QUEUED)
        remediation.status = RemediationState.QUEUED.value
        _clear_lease(remediation)

    def propose(self, remediation: Remediation) -> None:
        """running -> proposed. The caller must already have stored diff, diff_sha256, checks."""
        self._check(remediation, RemediationState.PROPOSED)
        remediation.status = RemediationState.PROPOSED.value
        remediation.reason_code = None
        remediation.finished_at = self._clock()
        _clear_lease(remediation)

    def reject(self, remediation: Remediation, code: RemediationReasonCode) -> None:
        """running -> rejected with a deterministic guard reason code."""
        if code not in REJECTED_REASON_CODES:
            raise ValueError(f"{code.value} is not a rejection reason code")
        self._check(remediation, RemediationState.REJECTED)
        remediation.status = RemediationState.REJECTED.value
        remediation.reason_code = code.value
        remediation.finished_at = self._clock()
        _clear_lease(remediation)

    def fail(self, remediation: Remediation, code: RemediationReasonCode) -> None:
        """queued|running -> failed with an operational failure reason code."""
        if code not in FAILED_REASON_CODES:
            raise ValueError(f"{code.value} is not a failure reason code")
        self._check(remediation, RemediationState.FAILED)
        remediation.status = RemediationState.FAILED.value
        remediation.reason_code = code.value
        remediation.finished_at = self._clock()
        _clear_lease(remediation)

    # -- operator transitions -----------------------------------------------------------------

    def accept(self, remediation: Remediation, actor_id: uuid.UUID) -> None:
        """proposed -> accepted by an authenticated operator."""
        self._decide(remediation, RemediationState.ACCEPTED, actor_id)

    def dismiss(self, remediation: Remediation, actor_id: uuid.UUID) -> None:
        """proposed -> dismissed by an authenticated operator."""
        self._decide(remediation, RemediationState.DISMISSED, actor_id)

    def auto_accept(self, remediation: Remediation) -> None:
        """proposed -> accepted by the platform's deterministic policy (no human actor).

        Only for proposals whose static checks all PASSED; the caller enforces that. The human
        approval gate moves to the pull-request merge, which always needs an operator.
        """
        self._check(remediation, RemediationState.ACCEPTED)
        remediation.status = RemediationState.ACCEPTED.value
        remediation.decided_by = None
        remediation.decided_at = self._clock()

    def supersede(self, remediation: Remediation) -> None:
        """proposed -> superseded when the operator regenerates the proposal."""
        self._check(remediation, RemediationState.SUPERSEDED)
        remediation.status = RemediationState.SUPERSEDED.value

    def _decide(self, remediation: Remediation, to: RemediationState, actor_id: uuid.UUID) -> None:
        self._check(remediation, to)
        remediation.status = to.value
        remediation.decided_by = actor_id
        remediation.decided_at = self._clock()
