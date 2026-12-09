"""API tests for remediation request/regenerate, reads, accept/dismiss and tenant isolation.

The API only creates queued attempts and records operator decisions; proposals are seeded
directly in the database because the worker that produces them is out of scope here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.findings.models import Finding, FindingHistory
from aiscp.identity.models import Organization
from aiscp.remediation.codes import CHECKS_SCHEMA_VERSION, VALIDATION_NOTICE
from aiscp.remediation.models import Remediation
from aiscp.remediation.repository import RemediationRepository
from aiscp.repositories.models import Repository
from tests.api.conftest import CSRF_HEADER, make_client

SHA = "c" * 40
AI_PROVIDER = "/api/v1/settings/ai-provider"
AI_VALUE = "sk-REMTEST-ai-key-0a1b2c3d4e5f6a7b8c9d"
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


# -- seeding helpers ------------------------------------------------------------------------


def _seed_org(db: Session, name: str) -> uuid.UUID:
    org_id = uuid.uuid7()
    db.add(Organization(id=org_id, name=name))
    db.commit()  # survive a route's rollback on 4xx (savepoint test session)
    return org_id


def _seed_repo(db: Session, org_id: uuid.UUID, num: int, *, can_read: bool = True) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"rem-{num}",
        full_name=f"acme/rem-{num}",
        clone_url=f"https://github.com/acme/rem-{num}.git",
        html_url=None,
        default_branch="main",
        connection_status="connected",
        can_read=can_read,
    )
    db.add(repo)
    db.commit()  # survive a route's rollback on 4xx (savepoint test session)
    return repo


def _seed_finding(
    db: Session, repo: Repository, *, status: str = "open", fp: str | None = None
) -> Finding:
    finding = Finding(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        fingerprint=fp or uuid.uuid4().hex + uuid.uuid4().hex,
        rule_id="INJ-EVAL-PY",
        rule_name="eval",
        category="injection",
        cwe="CWE-94",
        severity="high",
        scanner="aiscp-rules",
        file_path="app/main.py",
        line=7,
        end_line=7,
        description="eval on input",
        evidence="eval(x)",
        remediation="Do not eval.",
        commit_sha=SHA,
        first_seen_at=NOW,
        last_seen_at=NOW,
        status=status,
        status_changed_at=NOW,
        ignored_reason="noise" if status == "ignored" else None,
    )
    db.add(finding)
    db.commit()  # survive a route's rollback on 4xx (savepoint test session)
    return finding


def _checks(*, failed: bool = False, version: int = CHECKS_SCHEMA_VERSION) -> dict[str, Any]:
    return {
        "schema_version": version,
        "static_only": True,
        "notice": VALIDATION_NOTICE,
        "threshold_severity": "high",
        "checks": [
            {"name": "patch_guards", "result": "passed"},
            {
                "name": "originating_rule",
                "result": "failed" if failed else "passed",
                "rule_id": "INJ-EVAL-PY",
                "line": 7,
            },
            {
                "name": "new_findings",
                "result": "passed",
                "new_findings": [{"rule_id": "CRY-MD5", "severity": "low", "line": 9}],
            },
        ],
    }


def _seed_attempt(
    db: Session,
    finding: Finding,
    attempt_number: int,
    status: str,
    *,
    failed_check: bool = False,
    checks_version: int = CHECKS_SCHEMA_VERSION,
) -> Remediation:
    r = Remediation(
        id=uuid.uuid7(),
        organization_id=finding.organization_id,
        repository_id=finding.repository_id,
        finding_id=finding.id,
        attempt_number=attempt_number,
        status=status,
        commit_sha=finding.commit_sha,
        file_path=finding.file_path,
        max_attempts=2,
    )
    if status not in ("queued", "running"):
        r.finished_at = NOW
    if status in ("proposed", "accepted", "dismissed", "superseded", "rejected"):
        r.diff = "--- a/app/main.py\n+++ b/app/main.py\n@@ -7 +7 @@\n-eval(x)\n+int(x)\n"
        r.diff_sha256 = "d" * 64
        r.explanation = "Replace eval with int."
        r.model_notes = "internal notes"
    if status in ("proposed", "accepted", "dismissed", "superseded"):
        r.checks = _checks(failed=failed_check, version=checks_version)
        r.edit_start_line = 7
        r.edit_end_line = 7
    if status == "rejected":
        r.reason_code = "no_op"
    if status == "failed":
        r.reason_code = "provider_error"
    if status in ("accepted", "dismissed"):
        r.decided_at = NOW
    db.add(r)
    db.commit()  # survive a route's rollback on 4xx (savepoint test session)
    return r


def _configure_ai(client: TestClient) -> None:
    response = client.put(
        AI_PROVIDER, json={"provider": "anthropic", "model": "claude-x", "api_key": AI_VALUE}
    )
    assert response.status_code == 200, response.text


def _audit(db: Session, action: AuditAction) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action.value)).all())


def _rem_url(finding_id: uuid.UUID) -> str:
    return f"/api/v1/findings/{finding_id}/remediations"


@pytest.fixture
def repo(db_session: Session, default_org_id: uuid.UUID) -> Repository:
    return _seed_repo(db_session, default_org_id, 7401)


@pytest.fixture
def finding(db_session: Session, repo: Repository) -> Finding:
    return _seed_finding(db_session, repo)


@pytest.fixture
def ai_client(logged_in_client: TestClient) -> TestClient:
    _configure_ai(logged_in_client)
    return logged_in_client


# -- request / regenerate -------------------------------------------------------------------


def test_request_creates_queued_attempt_then_dedupes(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    first = ai_client.post(_rem_url(finding.id))
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["status"] == "queued"
    assert body["attempt_number"] == 1
    assert body["finding_id"] == str(finding.id)
    assert body["commit_sha"] == SHA
    assert body["file_path"] == "app/main.py"
    assert body["static_only"] is True
    assert body["validation_notice"] == VALIDATION_NOTICE
    assert body["accept_allowed"] is False
    assert body["checks"] == []
    assert AI_VALUE not in first.text
    events = _audit(db_session, AuditAction.REMEDIATION_REQUESTED)
    assert len(events) == 1
    assert events[0].metadata_["remediation_id"] == body["id"]
    assert events[0].metadata_["finding_id"] == str(finding.id)
    assert events[0].request_id

    second = ai_client.post(_rem_url(finding.id))
    assert second.status_code == 200, second.text
    assert second.json()["id"] == body["id"]
    count = db_session.scalar(
        select(func.count()).select_from(Remediation).where(Remediation.finding_id == finding.id)
    )
    assert count == 1
    assert len(_audit(db_session, AuditAction.REMEDIATION_REQUESTED)) == 1


def test_request_on_reopened_finding_is_allowed(
    ai_client: TestClient, db_session: Session, repo: Repository
) -> None:
    reopened = _seed_finding(db_session, repo, status="reopened")
    response = ai_client.post(_rem_url(reopened.id))
    assert response.status_code == 201, response.text


def test_regenerate_supersedes_current_proposal(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    proposed = _seed_attempt(db_session, finding, 1, "proposed")
    response = ai_client.post(_rem_url(finding.id))
    assert response.status_code == 201, response.text
    assert response.json()["attempt_number"] == 2
    assert response.json()["status"] == "queued"
    db_session.refresh(proposed)
    assert proposed.status == "superseded"
    events = _audit(db_session, AuditAction.REMEDIATION_REQUESTED)
    assert len(events) == 1
    assert events[0].metadata_["superseded_remediation_id"] == str(proposed.id)
    assert events[0].metadata_["attempt_number"] == 2


@pytest.mark.parametrize("previous", ["rejected", "failed", "dismissed"])
def test_request_after_terminal_attempt_creates_next(
    ai_client: TestClient, db_session: Session, finding: Finding, previous: str
) -> None:
    prior = _seed_attempt(db_session, finding, 1, previous)
    response = ai_client.post(_rem_url(finding.id))
    assert response.status_code == 201, response.text
    assert response.json()["attempt_number"] == 2
    db_session.refresh(prior)
    assert prior.status == previous


def test_request_at_attempt_cap_is_409(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    for n in range(1, 6):
        _seed_attempt(db_session, finding, n, "failed")
    response = ai_client.post(_rem_url(finding.id))
    assert response.status_code == 409, response.text
    listing = ai_client.get(_rem_url(finding.id)).json()
    assert listing["attempts_used"] == 5
    assert listing["attempt_cap"] == 5
    assert listing["eligible"] is False


@pytest.mark.parametrize("status", ["fixed", "removed", "ignored"])
def test_request_on_inactive_finding_is_409(
    ai_client: TestClient, db_session: Session, repo: Repository, status: str
) -> None:
    inactive = _seed_finding(db_session, repo, status=status)
    response = ai_client.post(_rem_url(inactive.id))
    assert response.status_code == 409, response.text
    assert ai_client.get(_rem_url(inactive.id)).json()["eligible"] is False


def test_request_on_unreadable_repository_is_409(
    ai_client: TestClient, db_session: Session, default_org_id: uuid.UUID
) -> None:
    blocked = _seed_repo(db_session, default_org_id, 7402, can_read=False)
    blocked_finding = _seed_finding(db_session, blocked)
    response = ai_client.post(_rem_url(blocked_finding.id))
    assert response.status_code == 409, response.text


def test_request_without_ai_configured_is_409(
    logged_in_client: TestClient, db_session: Session, finding: Finding
) -> None:
    response = logged_in_client.post(_rem_url(finding.id))
    assert response.status_code == 409, response.text
    assert db_session.scalar(select(func.count()).select_from(Remediation)) == 0


def test_request_with_provider_but_no_key_is_409(
    logged_in_client: TestClient, db_session: Session, finding: Finding
) -> None:
    response = logged_in_client.put(
        AI_PROVIDER,
        json={
            "provider": "openai_compatible",
            "model": "m",
            "base_url": "http://localhost:11434/v1",
        },
    )
    assert response.status_code == 200, response.text
    assert logged_in_client.post(_rem_url(finding.id)).status_code == 409


def test_other_tenant_finding_is_404(ai_client: TestClient, db_session: Session) -> None:
    other_org = _seed_org(db_session, "OtherRem")
    other_repo = _seed_repo(db_session, other_org, 7403)
    other_finding = _seed_finding(db_session, other_repo)
    other_attempt = _seed_attempt(db_session, other_finding, 1, "proposed")

    assert ai_client.post(_rem_url(other_finding.id)).status_code == 404
    assert ai_client.get(_rem_url(other_finding.id)).status_code == 404
    assert ai_client.get(f"/api/v1/remediations/{other_attempt.id}").status_code == 404
    assert ai_client.post(_rem_url(uuid.uuid7())).status_code == 404
    db_session.refresh(other_attempt)
    assert other_attempt.status == "proposed"


def test_request_requires_csrf_and_session(
    app: Any, ai_client: TestClient, finding: Finding
) -> None:
    token = ai_client.headers.pop(CSRF_HEADER)
    assert ai_client.post(_rem_url(finding.id)).status_code == 403
    ai_client.headers[CSRF_HEADER] = token

    anonymous = make_client(app)
    assert anonymous.post(_rem_url(finding.id)).status_code == 401
    assert anonymous.get(_rem_url(finding.id)).status_code == 401


def test_concurrent_request_returns_raced_active_attempt(
    ai_client: TestClient,
    db_session: Session,
    finding: Finding,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raced = _seed_attempt(db_session, finding, 1, "queued")
    real_find_active = RemediationRepository.find_active
    calls = {"n": 0}

    def first_miss(
        self: RemediationRepository, organization_id: uuid.UUID, finding_id: uuid.UUID
    ) -> Remediation | None:
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # simulate the other request committing after our check
        return real_find_active(self, organization_id, finding_id)

    monkeypatch.setattr(RemediationRepository, "find_active", first_miss)
    response = ai_client.post(_rem_url(finding.id))
    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(raced.id)
    assert calls["n"] == 2
    count = db_session.scalar(
        select(func.count()).select_from(Remediation).where(Remediation.finding_id == finding.id)
    )
    assert count == 1
    assert _audit(db_session, AuditAction.REMEDIATION_REQUESTED) == []


# -- reads --------------------------------------------------------------------------------


def test_list_returns_current_history_and_hides_rejected_patch(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    empty = ai_client.get(_rem_url(finding.id))
    assert empty.status_code == 200, empty.text
    assert empty.json() == {
        "current": None,
        "history": [],
        "attempts_used": 0,
        "attempt_cap": 5,
        "eligible": True,
    }

    a1 = _seed_attempt(db_session, finding, 1, "rejected")
    a2 = _seed_attempt(db_session, finding, 2, "superseded")
    a3 = _seed_attempt(db_session, finding, 3, "proposed")
    body = ai_client.get(_rem_url(finding.id)).json()
    assert body["current"]["id"] == str(a3.id)
    assert [h["id"] for h in body["history"]] == [str(a2.id), str(a1.id)]
    assert body["attempts_used"] == 3
    assert body["eligible"] is True

    current = body["current"]
    assert current["accept_allowed"] is True
    assert current["diff"].startswith("--- a/app/main.py")
    assert current["threshold_severity"] == "high"
    assert [c["name"] for c in current["checks"]] == [
        "patch_guards",
        "originating_rule",
        "new_findings",
    ]
    assert current["checks"][2]["new_findings"] == [
        {"rule_id": "CRY-MD5", "severity": "low", "line": 9}
    ]
    assert current["checks"][1]["rule_id"] == "INJ-EVAL-PY"
    for forbidden in ("model_notes", "lease_owner", "requested_by", "decided_by", "attempts"):
        assert forbidden not in current

    rejected = body["history"][1]
    assert rejected["status"] == "rejected"
    assert rejected["reason_code"] == "no_op"
    assert rejected["diff"] is None
    assert rejected["explanation"] is None
    assert rejected["accept_allowed"] is False
    assert body["history"][0]["accept_allowed"] is False


def test_get_single_remediation_and_unknown_schema_version(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    r = _seed_attempt(db_session, finding, 1, "proposed", checks_version=99)
    response = ai_client.get(f"/api/v1/remediations/{r.id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(r.id)
    assert body["checks"] == []
    assert body["accept_allowed"] is False
    assert ai_client.get(f"/api/v1/remediations/{uuid.uuid7()}").status_code == 404


# -- accept / dismiss ---------------------------------------------------------------------


def _decide(client: TestClient, remediation_id: uuid.UUID, action: str) -> Any:
    return client.post(f"/api/v1/remediations/{remediation_id}/{action}")


def _history_count(db: Session, finding_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(FindingHistory)
            .where(FindingHistory.finding_id == finding_id)
        )
        or 0
    )


def test_accept_proposed_attempt_keeps_finding_open(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    proposed = _seed_attempt(db_session, finding, 1, "proposed")
    history_before = _history_count(db_session, finding.id)

    response = _decide(ai_client, proposed.id, "accept")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "accepted"
    assert body["decided_at"] is not None
    assert body["accept_allowed"] is False

    db_session.refresh(finding)
    assert finding.status == "open"
    assert _history_count(db_session, finding.id) == history_before
    events = _audit(db_session, AuditAction.REMEDIATION_ACCEPTED)
    assert len(events) == 1
    assert events[0].metadata_ == {
        "remediation_id": str(proposed.id),
        "finding_id": str(finding.id),
        "attempt_number": 1,
        "diff_sha256": "d" * 64,
    }
    assert events[0].actor_user_id is not None
    assert events[0].request_id

    # A decided attempt cannot be decided again.
    assert _decide(ai_client, proposed.id, "accept").status_code == 409
    assert _decide(ai_client, proposed.id, "dismiss").status_code == 409


def test_accept_with_failed_check_is_409_but_dismiss_works(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    proposed = _seed_attempt(db_session, finding, 1, "proposed", failed_check=True)
    assert _decide(ai_client, proposed.id, "accept").status_code == 409
    db_session.refresh(proposed)
    assert proposed.status == "proposed"
    assert _audit(db_session, AuditAction.REMEDIATION_ACCEPTED) == []

    response = _decide(ai_client, proposed.id, "dismiss")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "dismissed"
    assert response.json()["decided_at"] is not None
    events = _audit(db_session, AuditAction.REMEDIATION_DISMISSED)
    assert len(events) == 1
    assert events[0].metadata_["remediation_id"] == str(proposed.id)
    assert events[0].metadata_["diff_sha256"] == "d" * 64
    db_session.refresh(finding)
    assert finding.status == "open"


def test_accept_with_unknown_checks_version_is_409(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    proposed = _seed_attempt(db_session, finding, 1, "proposed", checks_version=99)
    assert _decide(ai_client, proposed.id, "accept").status_code == 409


@pytest.mark.parametrize(
    "status", ["queued", "running", "rejected", "failed", "dismissed", "superseded", "accepted"]
)
def test_accept_and_dismiss_on_non_proposed_is_409(
    ai_client: TestClient, db_session: Session, finding: Finding, status: str
) -> None:
    attempt = _seed_attempt(db_session, finding, 1, status)
    assert _decide(ai_client, attempt.id, "accept").status_code == 409
    assert _decide(ai_client, attempt.id, "dismiss").status_code == 409
    db_session.refresh(attempt)
    assert attempt.status == status


def test_accept_on_non_current_proposed_attempt_is_409(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    stale = _seed_attempt(db_session, finding, 1, "proposed")
    _seed_attempt(db_session, finding, 2, "failed")
    assert _decide(ai_client, stale.id, "accept").status_code == 409
    db_session.refresh(stale)
    assert stale.status == "proposed"


def test_regenerate_then_accept_superseded_is_409(
    ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    proposed = _seed_attempt(db_session, finding, 1, "proposed")
    assert ai_client.post(_rem_url(finding.id)).status_code == 201
    assert _decide(ai_client, proposed.id, "accept").status_code == 409
    assert _decide(ai_client, proposed.id, "dismiss").status_code == 409


def test_decisions_are_tenant_scoped_and_csrf_protected(
    app: Any, ai_client: TestClient, db_session: Session, finding: Finding
) -> None:
    other_org = _seed_org(db_session, "OtherDecide")
    other_repo = _seed_repo(db_session, other_org, 7404)
    other_attempt = _seed_attempt(db_session, _seed_finding(db_session, other_repo), 1, "proposed")
    assert _decide(ai_client, other_attempt.id, "accept").status_code == 404
    assert _decide(ai_client, other_attempt.id, "dismiss").status_code == 404
    assert _decide(ai_client, uuid.uuid7(), "accept").status_code == 404
    db_session.refresh(other_attempt)
    assert other_attempt.status == "proposed"

    mine = _seed_attempt(db_session, finding, 1, "proposed")
    token = ai_client.headers.pop(CSRF_HEADER)
    assert _decide(ai_client, mine.id, "accept").status_code == 403
    assert _decide(ai_client, mine.id, "dismiss").status_code == 403
    ai_client.headers[CSRF_HEADER] = token
    assert _decide(make_client(app), mine.id, "accept").status_code == 401
    db_session.refresh(mine)
    assert mine.status == "proposed"
