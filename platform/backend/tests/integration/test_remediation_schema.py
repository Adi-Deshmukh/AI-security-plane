"""Integration tests for Phase 4 remediation DB constraints and the widened audit CHECK."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.findings.models import Finding
from aiscp.remediation.models import Remediation
from aiscp.repositories.models import Repository

SHA_A = "a" * 40
DIFF_SHA = "c" * 64
DIFF = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"
CHECKS: dict[str, object] = {"schema_version": 1, "static_only": True, "checks": []}


def _flush_savepoint(session: Session, row: object) -> None:
    with session.begin_nested():
        session.add(row)
        session.flush()


def _expect_violation(session: Session, row: object, constraint: str) -> None:
    with pytest.raises(IntegrityError) as excinfo:
        _flush_savepoint(session, row)
    assert constraint in str(excinfo.value)


def _seed_finding(session: Session, org_id: uuid.UUID, repo_num: int) -> Finding:
    repo = Repository(
        organization_id=org_id,
        provider="github",
        provider_repo_id=repo_num,
        owner="acme",
        name=f"rem-{repo_num}",
        full_name=f"acme/rem-{repo_num}",
        clone_url=f"https://github.com/acme/rem-{repo_num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    session.add(repo)
    session.flush()
    now = datetime.now(UTC)
    finding = Finding(
        organization_id=org_id,
        repository_id=repo.id,
        fingerprint="b" * 64,
        rule_id="INJ-SQL-01",
        rule_name="SQL string concat",
        category="injection",
        severity="high",
        scanner="aiscp-pattern-rules",
        file_path="app.py",
        line=10,
        description="Possible SQL injection.",
        evidence="cursor.execute('SELECT ' + x)",
        remediation="Use parameters.",
        commit_sha=SHA_A,
        first_seen_at=now,
        last_seen_at=now,
        status="open",
        status_changed_at=now,
    )
    session.add(finding)
    session.flush()
    return finding


def _rem(finding: Finding, **kw: object) -> Remediation:
    defaults: dict[str, object] = {
        "organization_id": finding.organization_id,
        "repository_id": finding.repository_id,
        "finding_id": finding.id,
        "attempt_number": 1,
        "status": "queued",
        "commit_sha": SHA_A,
        "file_path": "app.py",
        "max_attempts": 2,
    }
    defaults.update(kw)
    return Remediation(**defaults)


def _proposed(finding: Finding, **kw: object) -> Remediation:
    values: dict[str, object] = {
        "status": "proposed",
        "diff": DIFF,
        "diff_sha256": DIFF_SHA,
        "checks": CHECKS,
        "finished_at": datetime.now(UTC),
    }
    values.update(kw)
    return _rem(finding, **values)


def test_only_one_active_remediation_per_finding(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    finding = _seed_finding(db_session, default_org_id, 40001)
    _flush_savepoint(db_session, _rem(finding, attempt_number=1, status="queued"))

    _expect_violation(
        db_session,
        _rem(finding, attempt_number=2, status="queued"),
        "uq_remediations_finding_id_active",
    )
    _expect_violation(
        db_session,
        _rem(finding, attempt_number=2, status="running"),
        "uq_remediations_finding_id_active",
    )
    # A terminal attempt alongside the active one is allowed.
    _flush_savepoint(
        db_session,
        _rem(
            finding,
            attempt_number=2,
            status="rejected",
            reason_code="schema_invalid",
            finished_at=datetime.now(UTC),
        ),
    )


def test_attempt_number_unique_per_finding(db_session: Session, default_org_id: uuid.UUID) -> None:
    finding = _seed_finding(db_session, default_org_id, 40002)
    now = datetime.now(UTC)
    _flush_savepoint(
        db_session,
        _rem(finding, status="failed", reason_code="provider_error", finished_at=now),
    )
    _expect_violation(
        db_session,
        _rem(finding, status="failed", reason_code="provider_error", finished_at=now),
        "uq_remediations_finding_id_attempt_number",
    )
    _expect_violation(
        db_session, _rem(finding, attempt_number=0), "ck_remediations_attempt_number_positive"
    )


def test_patch_states_require_diff(db_session: Session, default_org_id: uuid.UUID) -> None:
    finding = _seed_finding(db_session, default_org_id, 40003)
    now = datetime.now(UTC)
    for status in ("proposed", "superseded"):
        _expect_violation(
            db_session,
            _rem(finding, status=status, finished_at=now),
            "ck_remediations_patch_states_require_diff",
        )
    _expect_violation(
        db_session,
        _proposed(finding, checks=None),
        "ck_remediations_patch_states_require_diff",
    )
    # Rejected rows may carry partial diagnostics (one-way implication).
    _flush_savepoint(
        db_session,
        _rem(
            finding,
            status="rejected",
            reason_code="apply_mismatch",
            diff=DIFF,
            finished_at=now,
        ),
    )
    _flush_savepoint(db_session, _proposed(finding, attempt_number=2))


def test_reason_code_tied_to_rejected_or_failed(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    finding = _seed_finding(db_session, default_org_id, 40004)
    now = datetime.now(UTC)
    _expect_violation(
        db_session,
        _rem(finding, status="rejected", finished_at=now),
        "ck_remediations_rejected_or_failed_requires_code",
    )
    _expect_violation(
        db_session,
        _rem(finding, status="queued", reason_code="provider_error"),
        "ck_remediations_rejected_or_failed_requires_code",
    )
    _expect_violation(
        db_session,
        _rem(finding, status="failed", reason_code="bogus", finished_at=now),
        "ck_remediations_reason_code",
    )
    _expect_violation(db_session, _rem(finding, status="bogus"), "ck_remediations_status")


def test_timestamps_tied_to_status(db_session: Session, default_org_id: uuid.UUID) -> None:
    finding = _seed_finding(db_session, default_org_id, 40005)
    now = datetime.now(UTC)
    _expect_violation(
        db_session,
        _rem(finding, status="running", finished_at=now),
        "ck_remediations_terminal_requires_finished_at",
    )
    _expect_violation(
        db_session,
        _proposed(finding, finished_at=None),
        "ck_remediations_terminal_requires_finished_at",
    )
    _expect_violation(
        db_session,
        _proposed(finding, status="accepted"),
        "ck_remediations_decided_requires_actor_time",
    )
    _expect_violation(
        db_session,
        _proposed(finding, decided_at=now),
        "ck_remediations_decided_requires_actor_time",
    )
    _flush_savepoint(db_session, _proposed(finding, status="accepted", decided_at=now))


def test_hex_length_and_range_checks(db_session: Session, default_org_id: uuid.UUID) -> None:
    finding = _seed_finding(db_session, default_org_id, 40006)
    _expect_violation(
        db_session, _rem(finding, commit_sha="A" * 40), "ck_remediations_commit_sha_hex40"
    )
    _expect_violation(db_session, _rem(finding, blob_sha="xyz"), "ck_remediations_blob_sha_hex40")
    _expect_violation(
        db_session, _rem(finding, diff_sha256="c" * 63), "ck_remediations_diff_sha256_hex64"
    )
    _expect_violation(db_session, _rem(finding, diff="x" * 262145), "ck_remediations_diff_length")
    _expect_violation(
        db_session, _rem(finding, explanation="x" * 8001), "ck_remediations_explanation_length"
    )
    _expect_violation(
        db_session,
        _rem(finding, edit_start_line=5, edit_end_line=4),
        "ck_remediations_edit_range_valid",
    )
    _expect_violation(
        db_session,
        _rem(finding, edit_start_line=0, edit_end_line=1),
        "ck_remediations_edit_range_valid",
    )
    _expect_violation(
        db_session, _rem(finding, attempts=-1), "ck_remediations_attempts_non_negative"
    )


def test_remediation_audit_actions_accepted(db_session: Session, default_org_id: uuid.UUID) -> None:
    for action in (
        AuditAction.REMEDIATION_REQUESTED,
        AuditAction.REMEDIATION_PROPOSED,
        AuditAction.REMEDIATION_REJECTED,
        AuditAction.REMEDIATION_FAILED,
        AuditAction.REMEDIATION_ACCEPTED,
        AuditAction.REMEDIATION_DISMISSED,
    ):
        db_session.add(
            AuditEvent(
                organization_id=default_org_id, action=action.value, target_type="remediation"
            )
        )
    db_session.flush()
    _expect_violation(
        db_session,
        AuditEvent(organization_id=default_org_id, action="remediation.merged"),
        "ck_audit_events_action",
    )


def test_finding_delete_cascades_to_remediations(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    finding = _seed_finding(db_session, default_org_id, 40007)
    rem = _rem(finding)
    _flush_savepoint(db_session, rem)
    rem_id = rem.id
    db_session.delete(finding)
    db_session.flush()
    db_session.expunge_all()
    assert db_session.get(Remediation, rem_id) is None
