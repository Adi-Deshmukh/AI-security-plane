# Fixtures (``github``, ``pr_client``) are shared by importing them from the PR API tests;
# pytest injects them by parameter name, which ruff reports as redefinition (F811).
# ruff: noqa: F811
"""Quick 261210-0z1: PRs open automatically; the operator only merges or closes.

The worker's sweep publishes fixes whose inline auto-publish never ran or failed, with
persisted backoff. A proposal with a FAILED check is never pushed; it is replaced by a fresh
attempt. A PR the operator closed is never reopened by the platform.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.core.config import Settings
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.identity.models import Organization, User
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.settings.models import AIProviderConfig
from aiscp.settings.service import CredentialService
from aiscp.worker.auto_publish import SweepResult, sweep_auto_publish
from tests.api.test_remediation_pull_requests_api import (  # noqa: F401 - fixtures used by name
    ORIGINAL,
    PATH,
    FakeGitHub,
    _audit,
    _BorrowedSession,
    _url,
    github,
    pr_client,
)
from tests.api.test_remediation_pull_requests_api import _seed as _seed_rem

T0 = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def _sweep(
    db: Session,
    settings: Settings,
    transport: httpx.MockTransport,
    clock: _Clock | None = None,
    **overrides: object,
) -> SweepResult:
    return sweep_auto_publish(
        settings=settings.model_copy(update={"remediation_auto_publish": True, **overrides}),
        session_factory=cast("Callable[[], Session]", lambda: _BorrowedSession(db)),
        client_factory=lambda: GitHubPullClient(transport=transport),
        clock=clock or _Clock(),
    )


def _gh(github: FakeGitHub) -> httpx.MockTransport:
    return httpx.MockTransport(github.handler)


def _pr_row(db: Session, rem: Remediation) -> RemediationPullRequest | None:
    return db.scalar(
        select(RemediationPullRequest).where(RemediationPullRequest.remediation_id == rem.id)
    )


def _attempts(db: Session, finding_id: uuid.UUID) -> list[Remediation]:
    return list(
        db.scalars(
            select(Remediation)
            .where(Remediation.finding_id == finding_id)
            .order_by(Remediation.attempt_number)
        )
    )


# -- sweep: publish what the inline auto-publish missed ---------------------------------------


def test_sweep_publishes_stale_proposal_and_accepted_fix_without_pr(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    proposal = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    accepted = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID, repo_num=9201)

    result = _sweep(db_session, api_settings, _gh(github))

    assert result.published == 2
    db_session.refresh(proposal)
    assert proposal.status == "accepted"
    assert _pr_row(db_session, proposal) is not None
    assert _pr_row(db_session, accepted) is not None
    assert len(github.pulls) == 2
    assert github.tree("main")[PATH] == ORIGINAL  # nothing merged without the operator


def test_sweep_never_reopens_a_pr_the_operator_closed(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    assert pr_client.post(_url(rem)).status_code == 201
    assert pr_client.post(_url(rem, "/close")).json()["status"] == "closed"

    result = _sweep(db_session, api_settings, _gh(github))

    assert result.published == 0
    assert len(github.pulls) == 1
    assert github.pulls[1]["state"] == "closed"


def test_sweep_disabled_flag_does_nothing(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    _seed_rem(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    result = _sweep(db_session, api_settings, _gh(github), remediation_auto_publish=False)
    assert result == SweepResult()
    assert github.pulls == {}


def test_sweep_backs_off_on_github_errors_and_gives_up_after_max_attempts(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    down = httpx.MockTransport(lambda request: httpx.Response(502))
    clock = _Clock()

    first = _sweep(db_session, api_settings, down, clock, remediation_auto_publish_max_attempts=2)
    assert first.failed == 1
    db_session.refresh(rem)
    assert rem.auto_publish_attempts == 1
    assert rem.auto_publish_error == "provider_error"
    assert rem.auto_publish_next_at is not None
    assert rem.auto_publish_next_at > clock.now

    # Not due yet: the sweep leaves it alone.
    again = _sweep(db_session, api_settings, down, clock, remediation_auto_publish_max_attempts=2)
    assert again == SweepResult()

    clock.now = rem.auto_publish_next_at + timedelta(seconds=1)
    second = _sweep(db_session, api_settings, down, clock, remediation_auto_publish_max_attempts=2)
    assert second.failed == 1
    db_session.refresh(rem)
    assert rem.auto_publish_attempts == 2
    assert rem.auto_publish_next_at is None  # exhausted: never retried automatically

    clock.now += timedelta(days=1)
    assert (
        _sweep(
            db_session, api_settings, _gh(github), clock, remediation_auto_publish_max_attempts=2
        )
        == SweepResult()
    )
    assert github.pulls == {}


def test_sweep_stops_at_once_when_the_scanned_lines_changed(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    github.commit({PATH: ORIGINAL.replace(b"eval(x)", b"exec(x)")}, "main")

    result = _sweep(db_session, api_settings, _gh(github))

    assert result.failed == 1
    db_session.refresh(rem)
    assert rem.auto_publish_error == "conflict"
    assert rem.auto_publish_next_at is None
    assert github.pulls == {}


def test_successful_publish_clears_retry_state(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    clock = _Clock()
    _sweep(db_session, api_settings, httpx.MockTransport(lambda r: httpx.Response(502)), clock)
    db_session.refresh(rem)
    assert rem.auto_publish_next_at is not None
    clock.now = rem.auto_publish_next_at + timedelta(seconds=1)

    assert _sweep(db_session, api_settings, _gh(github), clock).published == 1
    db_session.refresh(rem)
    assert rem.auto_publish_error is None
    assert rem.auto_publish_next_at is None


# -- FAILED checks: never pushed, replaced by a fresh attempt ----------------------------------


@pytest.fixture
def ai_configured(db_session: Session, api_settings: Settings, admin: User) -> None:
    db_session.add(
        AIProviderConfig(
            id=uuid.uuid7(),
            organization_id=DEFAULT_ORGANIZATION_ID,
            provider="openai",
            model="gpt-test",
            base_url=None,
        )
    )
    CredentialService(db_session, api_settings).put(
        Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=admin.id),
        "ai_api_key",
        SecretStr("sk-auto-publish-test"),
    )
    db_session.commit()


@pytest.mark.usefixtures("ai_configured")
def test_failed_check_proposal_is_never_published_and_is_requeued(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID, status="proposed", failed_check=True)

    result = _sweep(db_session, api_settings, _gh(github))

    assert result.requeued == 1
    assert github.pulls == {}
    attempts = _attempts(db_session, rem.finding_id)
    assert [a.status for a in attempts] == ["superseded", "queued"]
    assert attempts[1].requested_by is None
    requested = _audit(db_session, AuditAction.REMEDIATION_REQUESTED)
    assert requested[-1].actor_user_id is None
    assert requested[-1].metadata_["trigger"] == "auto_retry_failed_checks"


@pytest.mark.usefixtures("ai_configured")
def test_failed_check_proposal_stays_when_attempts_are_exhausted(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID, status="proposed", failed_check=True)

    result = _sweep(db_session, api_settings, _gh(github), remediation_max_attempts_per_finding=1)

    assert result.requeued == 0
    assert github.pulls == {}
    assert [a.status for a in _attempts(db_session, rem.finding_id)] == ["proposed"]
    db_session.refresh(rem)
    assert rem.auto_publish_error == "checks_not_proven"
    # Marked, so later sweeps leave it alone instead of re-selecting it forever.
    assert _sweep(db_session, api_settings, _gh(github)) == SweepResult()


# -- close: the operator's "do not merge" decision ---------------------------------------------


def test_close_closes_pr_on_github_and_deletes_branch(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    branch = pr_client.post(_url(rem)).json()["branch_name"]

    resp = pr_client.post(_url(rem, "/close"))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "closed"
    assert body["branch_deleted"] is True
    assert github.pulls[1]["state"] == "closed"
    assert branch not in github.branches
    assert github.tree("main")[PATH] == ORIGINAL
    closed = _audit(db_session, AuditAction.REMEDIATION_PR_CLOSED)
    assert closed[-1].actor_user_id is not None
    # Idempotent.
    assert pr_client.post(_url(rem, "/close")).json()["status"] == "closed"


def test_close_refuses_a_merged_pr(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    assert pr_client.post(_url(rem, "/merge")).json()["status"] == "merged"
    assert pr_client.post(_url(rem, "/close")).status_code == 409


def test_close_merged_on_github_is_recorded_as_merged_not_closed(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    github.merge_on_github(1)
    resp = pr_client.post(_url(rem, "/close"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "merged"
    row = _pr_row(db_session, rem)
    assert row is not None
    db_session.refresh(row)
    assert row.status == "merged"


def test_close_without_pr_is_404(pr_client: TestClient, db_session: Session) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    assert pr_client.post(_url(rem, "/close")).status_code == 404


def test_close_other_tenant_is_404(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    other = uuid.uuid7()
    db_session.add(Organization(id=other, name="other-close"))
    db_session.commit()
    rem = _seed_rem(db_session, other, repo_num=9202)
    assert pr_client.post(_url(rem, "/close")).status_code == 404
    assert github.calls == []


def test_close_requires_csrf(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed_rem(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    token = pr_client.headers.pop("X-CSRF-Token")
    try:
        assert pr_client.post(_url(rem, "/close")).status_code == 403
    finally:
        pr_client.headers["X-CSRF-Token"] = token
    assert github.pulls[1]["state"] == "open"
