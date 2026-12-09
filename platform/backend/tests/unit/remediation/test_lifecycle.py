"""Unit tests for the remediation state machine (no database)."""

import uuid
from datetime import UTC, datetime

import pytest

from aiscp.remediation.codes import (
    ACTIVE_REMEDIATION_STATES,
    FAILED_REASON_CODES,
    REJECTED_REASON_CODES,
    TERMINAL_REMEDIATION_STATES,
    RemediationReasonCode,
    RemediationState,
)
from aiscp.remediation.lifecycle import (
    ALLOWED_TRANSITIONS,
    InvalidRemediationTransition,
    RemediationLifecycle,
)
from aiscp.remediation.models import Remediation

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
ACTOR = uuid.UUID("00000000-0000-7000-8000-000000000001")


def _clock() -> datetime:
    return NOW


@pytest.fixture
def lifecycle() -> RemediationLifecycle:
    return RemediationLifecycle(clock=_clock)


def _remediation(status: RemediationState = RemediationState.QUEUED) -> Remediation:
    return Remediation(
        organization_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        finding_id=uuid.uuid4(),
        attempt_number=1,
        status=status.value,
        commit_sha="a" * 40,
        file_path="src/app.py",
        attempts=0,
        max_attempts=2,
    )


def _running(lifecycle: RemediationLifecycle) -> Remediation:
    r = _remediation()
    r.lease_owner = "worker-1"
    r.lease_expires_at = NOW
    r.heartbeat_at = NOW
    lifecycle.start(r)
    return r


def test_state_sets_partition_all_states() -> None:
    assert set(RemediationState) == ACTIVE_REMEDIATION_STATES | TERMINAL_REMEDIATION_STATES
    assert not ACTIVE_REMEDIATION_STATES & TERMINAL_REMEDIATION_STATES
    assert set(RemediationReasonCode) == REJECTED_REASON_CODES | FAILED_REASON_CODES
    assert not REJECTED_REASON_CODES & FAILED_REASON_CODES
    assert all(value == value.lower() for value in RemediationState)
    assert all(value == value.lower() for value in RemediationReasonCode)


def test_operator_states_are_only_reachable_from_proposed() -> None:
    operator_states = {
        RemediationState.ACCEPTED,
        RemediationState.DISMISSED,
        RemediationState.SUPERSEDED,
    }
    for source, targets in ALLOWED_TRANSITIONS.items():
        if source is not RemediationState.PROPOSED:
            assert not targets & operator_states


def test_start_moves_queued_to_running(lifecycle: RemediationLifecycle) -> None:
    r = _remediation()
    lifecycle.start(r)
    assert r.status == RemediationState.RUNNING
    assert r.started_at == NOW
    assert r.finished_at is None


def test_start_on_running_raises(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    with pytest.raises(InvalidRemediationTransition, match="from running to running"):
        lifecycle.start(r)


def test_propose_from_running_sets_finished_at_and_clears_lease(
    lifecycle: RemediationLifecycle,
) -> None:
    r = _running(lifecycle)
    lifecycle.propose(r)
    assert r.status == RemediationState.PROPOSED
    assert r.finished_at == NOW
    assert r.reason_code is None
    assert r.lease_owner is None
    assert r.lease_expires_at is None
    assert r.heartbeat_at is None


def test_propose_from_queued_raises(lifecycle: RemediationLifecycle) -> None:
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.propose(_remediation())


def test_worker_can_never_reach_operator_states(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.accept(r, ACTOR)
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.dismiss(r, ACTOR)
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.supersede(r)
    assert r.status == RemediationState.RUNNING


@pytest.mark.parametrize("source", [RemediationState.QUEUED, RemediationState.RUNNING])
def test_fail_from_active_states(lifecycle: RemediationLifecycle, source: RemediationState) -> None:
    r = _running(lifecycle) if source is RemediationState.RUNNING else _remediation()
    lifecycle.fail(r, RemediationReasonCode.PROVIDER_ERROR)
    assert r.status == RemediationState.FAILED
    assert r.reason_code == RemediationReasonCode.PROVIDER_ERROR
    assert r.finished_at == NOW
    assert r.lease_owner is None


def test_fail_with_rejected_only_code_raises(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    with pytest.raises(ValueError, match="schema_invalid"):
        lifecycle.fail(r, RemediationReasonCode.SCHEMA_INVALID)
    assert r.status == RemediationState.RUNNING


def test_fail_from_terminal_raises(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    lifecycle.propose(r)
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.fail(r, RemediationReasonCode.INTERNAL_ERROR)


def test_reject_from_running(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    lifecycle.reject(r, RemediationReasonCode.REDACTED_RANGE)
    assert r.status == RemediationState.REJECTED
    assert r.reason_code == RemediationReasonCode.REDACTED_RANGE
    assert r.finished_at == NOW


def test_reject_with_failed_only_code_raises(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    with pytest.raises(ValueError, match="provider_timeout"):
        lifecycle.reject(r, RemediationReasonCode.PROVIDER_TIMEOUT)
    assert r.status == RemediationState.RUNNING


def test_reject_from_queued_raises(lifecycle: RemediationLifecycle) -> None:
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.reject(_remediation(), RemediationReasonCode.NO_OP)


def test_requeue_clears_lease(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    lifecycle.requeue(r)
    assert r.status == RemediationState.QUEUED
    assert r.lease_owner is None
    assert r.lease_expires_at is None
    assert r.heartbeat_at is None
    assert r.finished_at is None


@pytest.mark.parametrize("decision", ["accept", "dismiss"])
def test_operator_decision_from_proposed(lifecycle: RemediationLifecycle, decision: str) -> None:
    r = _running(lifecycle)
    lifecycle.propose(r)
    getattr(lifecycle, decision)(r, ACTOR)
    expected = RemediationState.ACCEPTED if decision == "accept" else RemediationState.DISMISSED
    assert r.status == expected
    assert r.decided_by == ACTOR
    assert r.decided_at == NOW


@pytest.mark.parametrize("decision", ["accept", "dismiss"])
def test_operator_decision_from_rejected_raises(
    lifecycle: RemediationLifecycle, decision: str
) -> None:
    r = _running(lifecycle)
    lifecycle.reject(r, RemediationReasonCode.PATH_ESCAPE)
    with pytest.raises(InvalidRemediationTransition, match="from rejected to "):
        getattr(lifecycle, decision)(r, ACTOR)
    assert r.decided_at is None


def test_supersede_only_from_proposed(lifecycle: RemediationLifecycle) -> None:
    r = _running(lifecycle)
    lifecycle.propose(r)
    lifecycle.supersede(r)
    assert r.status == RemediationState.SUPERSEDED
    assert r.decided_at is None

    failed = _remediation()
    lifecycle.fail(failed, RemediationReasonCode.AI_NOT_CONFIGURED)
    with pytest.raises(InvalidRemediationTransition):
        lifecycle.supersede(failed)


def test_terminal_states_have_no_outgoing_transitions_except_proposed() -> None:
    for state in TERMINAL_REMEDIATION_STATES - {RemediationState.PROPOSED}:
        assert ALLOWED_TRANSITIONS[state] == frozenset()
