"""API tests for scan trigger, history, detail, and cancellation endpoints."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.ai.types import AiScanSummary, AiStatus
from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings
from aiscp.core.scope import Scope
from aiscp.identity.models import Organization, User
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import FileError
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.settings.service import CredentialService
from tests.api.conftest import ADMIN_EMAIL, make_client

SHA_1 = "1" * 40
SHA_2 = "2" * 40


def _seed_repo(
    db: Session,
    org_id: uuid.UUID,
    *,
    num: int,
    can_read: bool = True,
) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"api-scan-{num}",
        full_name=f"acme/api-scan-{num}",
        clone_url=f"https://github.com/acme/api-scan-{num}.git",
        html_url=f"https://github.com/acme/api-scan-{num}",
        default_branch="main",
        connection_status="connected",
        can_read=can_read,
    )
    db.add(repo)
    db.flush()
    return repo


def test_trigger_dedupe_validation_auth_and_tenant_isolation(
    app: FastAPI,
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, num=901)
    unreadable = _seed_repo(db_session, default_org_id, num=902, can_read=False)
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="OtherApi"))
    db_session.flush()
    other_repo = _seed_repo(db_session, other_org, num=903)
    db_session.commit()

    url = f"/api/v1/repositories/{repo.id}/scans"

    # Unauthenticated -> 401
    anon = make_client(app)
    assert anon.post(url, json={"mode": "full"}).status_code == 401

    # Missing CSRF -> 403
    no_csrf = make_client(app)
    no_csrf.cookies.update(logged_in_client.cookies)
    assert no_csrf.post(url, json={"mode": "full"}).status_code == 403

    # Validation errors -> 422 without echoing unknown fields
    assert logged_in_client.post(url, json={"mode": "full", "before_sha": SHA_1}).status_code == 422
    assert (
        logged_in_client.post(url, json={"mode": "full", "after_sha": "BADSHA"}).status_code == 422
    )
    unknown_resp = logged_in_client.post(
        url, json={"mode": "full", "unexpected_secret_key": "sentinel"}
    )
    assert unknown_resp.status_code == 422
    assert "sentinel" not in unknown_resp.text

    # Unreadable -> 409 problem, other org -> 404
    assert (
        logged_in_client.post(
            f"/api/v1/repositories/{unreadable.id}/scans", json={"mode": "full"}
        ).status_code
        == 409
    )
    assert (
        logged_in_client.post(
            f"/api/v1/repositories/{other_repo.id}/scans", json={"mode": "full"}
        ).status_code
        == 404
    )

    # Trigger full -> 201 created=true; repeat -> 200 created=false
    r1 = logged_in_client.post(url, json={"mode": "full"})
    assert r1.status_code == 201
    body1 = r1.json()
    assert body1["created"] is True
    assert body1["scan"]["status"] == "pending"
    assert body1["scan"]["counts"] is None
    assert "lease_owner" not in body1["scan"]
    assert "config_snapshot" not in body1["scan"]

    r2 = logged_in_client.post(url, json={"mode": "incremental"})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["created"] is False
    assert body2["scan"]["id"] == body1["scan"]["id"]

    # Audit has exactly one triggered row
    trig_audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.action == AuditAction.SCAN_TRIGGERED.value,
            )
        )
    )
    assert len(trig_audits) == 1


def test_history_pagination_detail_errors_and_failed_counts_null(
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, num=904)
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="OtherHist"))
    db_session.flush()
    other_repo = _seed_repo(db_session, other_org, num=905)

    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)

    # First scan: failed
    s1_resp = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    assert s1_resp.status_code == 201
    s1 = db_session.get(Scan, uuid.UUID(s1_resp.json()["scan"]["id"]))
    assert s1 is not None
    s1.created_at = t0
    lc.transition(s1, ScanState.RUNNING, at=t0 + timedelta(seconds=2))
    lc.fail(s1, ScanFailureCode.GIT_TIMEOUT, at=t0 + timedelta(seconds=10))
    db_session.flush()

    # Second scan: completed with 1 finding and 2 file errors
    s2_resp = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    assert s2_resp.status_code == 201
    s2_id = uuid.UUID(s2_resp.json()["scan"]["id"])
    s2 = db_session.get(Scan, s2_id)
    assert s2 is not None
    s2.created_at = t0 + timedelta(seconds=20)
    lc.transition(s2, ScanState.RUNNING, at=t0 + timedelta(seconds=21))
    lc.complete(
        s2,
        ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_1,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"app.py"}),
            scanned_paths=frozenset({"app.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"CRY-MD5"}),
            findings=(
                NormalizedFinding(
                    fingerprint="a" * 64,
                    rule_id="CRY-MD5",
                    rule_name="MD5",
                    category="cryptography",
                    cwe="CWE-327",
                    severity="high",
                    scanner=SCANNER_NAME,
                    file_path="app.py",
                    line=1,
                    end_line=1,
                    description="May indicate MD5.",
                    evidence="hashlib.md5(x)",
                    remediation="Use SHA-256.",
                ),
            ),
            file_errors=(
                FileError(path="bad1.py", code="engine_error", message="failed"),
                FileError(path="bad2.py", code="invalid_path", message="bad path"),
            ),
            files_skipped=1,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
        ),
        at=t0 + timedelta(seconds=30),
    )
    db_session.flush()

    # Third scan in other org -> 404
    other_scan = Scan(
        id=uuid.uuid7(),
        organization_id=other_org,
        repository_id=other_repo.id,
        requested_mode="full",
        status="pending",
        max_attempts=3,
    )
    db_session.add(other_scan)
    db_session.commit()
    assert logged_in_client.get(f"/api/v1/scans/{other_scan.id}").status_code == 404

    # History pagination (newest first, limit=1 + next_before)
    page1 = logged_in_client.get(f"/api/v1/repositories/{repo.id}/scans?limit=1")
    assert page1.status_code == 200
    d1 = page1.json()
    assert [item["id"] for item in d1["items"]] == [str(s2_id)]
    assert d1["next_before"] is not None

    page2 = logged_in_client.get(
        f"/api/v1/repositories/{repo.id}/scans",
        params={"limit": 1, "before": d1["next_before"]},
    )
    assert page2.status_code == 200
    assert [item["id"] for item in page2.json()["items"]] == [str(s1.id)]
    assert page2.json()["next_before"] is None

    # Failed scan counts are NULL
    fail_detail = logged_in_client.get(f"/api/v1/scans/{s1.id}").json()
    assert fail_detail["status"] == "failed"
    assert fail_detail["failure_code"] == "git_timeout"
    assert fail_detail["failure_reason"]
    assert fail_detail["counts"] is None

    # Completed scan counts and file errors populated cleanly
    ok_detail = logged_in_client.get(f"/api/v1/scans/{s2_id}").json()
    assert ok_detail["status"] == "completed"
    assert ok_detail["duration_seconds"] > 0
    assert ok_detail["counts"]["findings"] == 1
    assert ok_detail["counts"]["high"] == 1
    assert ok_detail["counts"]["error_count"] == 2
    assert len(ok_detail["file_errors"]) == 2


def test_cancel_scan_http_semantics(
    app: FastAPI,
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, num=906)
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="OtherCan"))
    db_session.flush()
    other_repo = _seed_repo(db_session, other_org, num=907)
    other_scan = Scan(
        id=uuid.uuid7(),
        organization_id=other_org,
        repository_id=other_repo.id,
        requested_mode="full",
        status="pending",
        max_attempts=3,
    )
    db_session.add(other_scan)
    db_session.commit()

    # Pending scan -> 200 cancelled, repeat -> 200 idempotent
    r1 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    scan1_id = r1.json()["scan"]["id"]

    # Auth / CSRF / cross-org checks
    anon = make_client(app)
    assert anon.post(f"/api/v1/scans/{scan1_id}/cancel").status_code == 401
    no_csrf = make_client(app)
    no_csrf.cookies.update(logged_in_client.cookies)
    assert no_csrf.post(f"/api/v1/scans/{scan1_id}/cancel").status_code == 403
    assert logged_in_client.post(f"/api/v1/scans/{other_scan.id}/cancel").status_code == 404

    c1 = logged_in_client.post(f"/api/v1/scans/{scan1_id}/cancel")
    assert c1.status_code == 200
    b1 = c1.json()
    assert b1["status"] == "cancelled"
    assert b1["counts"] is None
    assert b1["failure_code"] is None
    assert b1["cancelled_by_email"] == ADMIN_EMAIL
    assert b1["finished_at"] is not None

    c1_rep = logged_in_client.post(f"/api/v1/scans/{scan1_id}/cancel")
    assert c1_rep.status_code == 200
    assert c1_rep.json()["status"] == "cancelled"

    # Retrigger after cancel -> 201 created=true; seed running -> 202 cancel_requested
    r2 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    assert r2.status_code == 201
    scan2_id = r2.json()["scan"]["id"]
    scan2 = db_session.get(Scan, uuid.UUID(scan2_id))
    assert scan2 is not None
    ScanLifecycle(db_session).transition(scan2, ScanState.RUNNING)
    db_session.flush()

    c2 = logged_in_client.post(f"/api/v1/scans/{scan2_id}/cancel")
    assert c2.status_code == 202
    assert c2.json()["status"] == "running"
    assert c2.json()["cancel_requested_at"] is not None

    c2_rep = logged_in_client.post(f"/api/v1/scans/{scan2_id}/cancel")
    assert c2_rep.status_code == 202
    req_audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.target_id == scan2_id,
                AuditEvent.action == AuditAction.SCAN_CANCEL_REQUESTED.value,
            )
        )
    )
    assert len(req_audits) == 1

    # Completed scan refuses cancel with 409 problem+json
    ScanLifecycle(db_session).cancel(scan2)
    db_session.flush()
    r3 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    scan3 = db_session.get(Scan, uuid.UUID(r3.json()["scan"]["id"]))
    assert scan3 is not None
    ScanLifecycle(db_session).transition(scan3, ScanState.RUNNING)
    ScanLifecycle(db_session).fail(scan3, ScanFailureCode.GIT_AUTH)
    db_session.flush()

    c3 = logged_in_client.post(f"/api/v1/scans/{scan3.id}/cancel")
    assert c3.status_code == 409
    assert c3.headers["content-type"].startswith("application/problem+json")


def test_ai_analysis_exposed_on_scan_list_and_detail_without_key(
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
    api_settings: Settings,
    admin: User,
) -> None:
    """Quick task 261209-0o7: ai_analysis provenance is exposed; the AI key never is."""
    canary = "sk-canary-" + secrets.token_hex(16)
    scope = Scope(organization_id=default_org_id, user_id=admin.id)
    CredentialService(db_session, api_settings).put(scope, "ai_api_key", SecretStr(canary))
    repo = _seed_repo(db_session, default_org_id, num=7301)

    created = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    assert created.status_code in (200, 201, 202)
    assert created.json()["scan"]["ai_analysis"] is None  # pending scans have no AI provenance
    scan = db_session.get(Scan, uuid.UUID(created.json()["scan"]["id"]))
    assert scan is not None

    t0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)
    lc.transition(scan, ScanState.RUNNING, at=t0)
    lc.complete(
        scan,
        ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_1,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"a.py"}),
            scanned_paths=frozenset({"a.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset(),
            findings=(),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
            ai=AiScanSummary(
                status=AiStatus.PARTIAL,
                provider="openai",
                model="gpt-x",
                prompt_version="2026-12-09.1",
                files_analyzed=12,
                files_skipped=3,
                notices=("AI analysis skipped 3 files (per-scan limit 12)",),
            ),
        ),
        at=t0 + timedelta(seconds=2),
    )
    db_session.flush()

    detail = logged_in_client.get(f"/api/v1/scans/{scan.id}")
    listing = logged_in_client.get(f"/api/v1/repositories/{repo.id}/scans")
    repo_resp = logged_in_client.get(f"/api/v1/repositories/{repo.id}")
    for resp in (detail, listing, repo_resp):
        assert resp.status_code == 200
        assert canary not in resp.text
    ai = detail.json()["ai_analysis"]
    assert ai["status"] == "partial"
    assert ai["provider"] == "openai"
    assert ai["model"] == "gpt-x"
    assert ai["files_analyzed"] == 12
    assert ai["files_skipped"] == 3
    assert ai["notices"] == ["AI analysis skipped 3 files (per-scan limit 12)"]
    assert set(ai) == {
        "status",
        "provider",
        "model",
        "prompt_version",
        "files_analyzed",
        "files_skipped",
        "files_failed",
        "findings_reported",
        "findings_rejected",
        "hints_confirmed",
        "hints_rejected",
        "hints_unanswered",
        "notices",
    }
    assert listing.json()["items"][0]["ai_analysis"]["status"] == "partial"
    assert repo_resp.json()["last_scan_ai_status"] == "partial"
