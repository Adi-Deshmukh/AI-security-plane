"""API tests for findings list, filtering, summary, detail, ignore/unignore, and isolation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.findings.models import Finding
from aiscp.identity.models import Organization
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import SeverityName
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from tests.api.conftest import make_client

SHA_1 = "a" * 40


def _seed_repo(db: Session, org_id: uuid.UUID, num: int, *, html_url: str | None) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"find-{num}",
        full_name=f"acme/find-{num}",
        clone_url=f"https://github.com/acme/find-{num}.git",
        html_url=html_url,
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    db.add(repo)
    db.flush()
    return repo


def _nf(
    fp_char: str,
    *,
    rule_id: str,
    severity: SeverityName,
    path: str,
    scanner: str = SCANNER_NAME,
) -> NormalizedFinding:
    return NormalizedFinding(
        fingerprint=fp_char * 64,
        rule_id=rule_id,
        rule_name=rule_id,
        category="injection",
        cwe="CWE-94",
        severity=severity,
        scanner=scanner,
        file_path=path,
        line=7,
        end_line=7,
        description="May indicate issue.",
        evidence="eval(x)",
        remediation="Fix it.",
    )


def test_list_filters_summary_detail_and_cross_org_isolation(
    app: FastAPI,
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo1 = _seed_repo(
        db_session,
        default_org_id,
        930,
        html_url="https://github.com/acme/find-930",
    )
    repo2 = _seed_repo(db_session, default_org_id, 931, html_url=None)
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="OtherFind"))
    db_session.flush()
    other_repo = _seed_repo(db_session, other_org, 932, html_url=None)

    t0 = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)

    def complete_scan(
        repo: Repository,
        commit: str,
        items: tuple[NormalizedFinding, ...],
        dt: timedelta,
        *,
        extra_paths: frozenset[str] = frozenset(),
    ) -> Scan:
        s = Scan(
            id=uuid.uuid7(),
            organization_id=repo.organization_id,
            repository_id=repo.id,
            requested_mode="full",
            status=ScanState.PENDING.value,
            max_attempts=3,
        )
        db_session.add(s)
        db_session.flush()
        lc.transition(s, ScanState.RUNNING, at=t0 + dt)
        paths = frozenset({i.file_path for i in items}) | extra_paths
        lc.complete(
            s,
            ScanOutcome(
                effective_mode=ScanMode.FULL,
                commit_sha=commit,
                before_sha=None,
                fallback_reason=None,
                tree_paths=paths,
                scanned_paths=paths,
                deleted_paths=frozenset(),
                active_rule_ids=frozenset({"INJ-EVAL-PY", "CRY-MD5"}),
                findings=items,
                file_errors=(),
                files_skipped=0,
                engine_version="1.0.0",
                ruleset_hash="h" * 64,
                config_snapshot={},
            ),
            at=t0 + dt + timedelta(seconds=1),
        )
        return s

    s1 = complete_scan(
        repo1,
        SHA_1,
        (
            _nf("1", rule_id="INJ-EVAL-PY", severity="critical", path="dir with space/a.py"),
            _nf("2", rule_id="CRY-MD5", severity="medium", path="b.py"),
        ),
        timedelta(seconds=0),
    )
    # Second scan on repo1 introduces '3', keeps 'b.py' in scanned tree -> '2' fixed!
    s2 = complete_scan(
        repo1,
        SHA_1,
        (
            _nf("1", rule_id="INJ-EVAL-PY", severity="critical", path="dir with space/a.py"),
            _nf("3", rule_id="INJ-EVAL-PY", severity="high", path="c.py"),
        ),
        timedelta(minutes=1),
        extra_paths=frozenset({"b.py"}),
    )
    complete_scan(
        repo2,
        SHA_1,
        (_nf("4", rule_id="CRY-MD5", severity="low", path="d.py"),),
        timedelta(minutes=2),
    )
    # Seed finding in second org -> invisible to caller!
    complete_scan(
        other_repo,
        SHA_1,
        (_nf("9", rule_id="CRY-MD5", severity="critical", path="secret.py"),),
        timedelta(minutes=3),
    )
    db_session.commit()

    assert make_client(app).get("/api/v1/findings").status_code == 401

    all_resp = logged_in_client.get("/api/v1/findings")
    assert all_resp.status_code == 200
    all_body = all_resp.json()
    assert all_body["total"] == 4
    # Severity rank ordering: critical -> high -> medium -> low
    assert [i["severity"] for i in all_body["items"]] == ["critical", "high", "medium", "low"]

    # Filters
    f_sev = logged_in_client.get("/api/v1/findings?severity=critical&severity=high").json()
    assert f_sev["total"] == 2
    f_repo = logged_in_client.get(f"/api/v1/findings?repository_id={repo2.id}").json()
    assert f_repo["total"] == 1
    f_status = logged_in_client.get("/api/v1/findings?status=fixed").json()
    assert f_status["total"] == 1
    f_rule = logged_in_client.get("/api/v1/findings?rule_id=INJ-EVAL-PY").json()
    assert f_rule["total"] == 2
    f_scanner = logged_in_client.get(f"/api/v1/findings?scanner={SCANNER_NAME}").json()
    assert f_scanner["total"] == 4
    f_new = logged_in_client.get(f"/api/v1/findings?new_in_scan={s2.id}").json()
    assert f_new["total"] == 1
    assert f_new["items"][0]["file_path"] == "c.py"
    _ = s1

    assert logged_in_client.get("/api/v1/findings?severity=bogus").status_code == 422
    assert logged_in_client.get("/api/v1/findings?page_size=101").status_code == 422
    # Quick task 261209-0o7: aiscp-llm rule ids ("llm:CWE-89", "llm:auth_session") are filterable.
    assert logged_in_client.get("/api/v1/findings?rule_id=llm:CWE-89").status_code == 200
    assert logged_in_client.get("/api/v1/findings?rule_id=llm:auth_session").status_code == 200
    assert logged_in_client.get("/api/v1/findings?rule_id=%3Cscript%3E").status_code == 422

    # Summary excludes other_org and counts open + reopened as open
    summary = logged_in_client.get("/api/v1/findings/summary").json()
    assert summary["open_by_severity"] == {
        "critical": 1,
        "high": 1,
        "medium": 0,
        "low": 1,
        "info": 0,
    }
    assert summary["by_status"]["open"] == 3
    assert summary["by_status"]["fixed"] == 1
    assert summary["repositories_with_open"] == 2

    # Detail + percent-encoded source_url + worker history + cross-org 404
    crit_id = all_body["items"][0]["id"]
    detail = logged_in_client.get(f"/api/v1/findings/{crit_id}").json()
    assert (
        detail["source_url"]
        == f"https://github.com/acme/find-930/blob/{SHA_1}/dir%20with%20space/a.py"
    )
    assert detail["history"][0]["actor"] == "worker"

    no_html_id = f_repo["items"][0]["id"]
    assert logged_in_client.get(f"/api/v1/findings/{no_html_id}").json()["source_url"] is None

    other_finding_id = db_session.scalar(
        select(Finding.id).where(Finding.repository_id == other_repo.id)
    )
    assert logged_in_client.get(f"/api/v1/findings/{other_finding_id}").status_code == 404
    assert (
        logged_in_client.post(
            f"/api/v1/findings/{other_finding_id}/ignore",
            json={"reason": "cross org test"},
        ).status_code
        == 404
    )


def test_human_ignore_and_unignore_lifecycle(
    app: FastAPI,
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, 935, html_url=None)
    t0 = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)
    s1 = Scan(
        id=uuid.uuid7(),
        organization_id=default_org_id,
        repository_id=repo.id,
        requested_mode="full",
        status=ScanState.PENDING.value,
        max_attempts=3,
    )
    db_session.add(s1)
    db_session.flush()
    lc.transition(s1, ScanState.RUNNING, at=t0)
    lc.complete(
        s1,
        ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_1,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"a.py"}),
            scanned_paths=frozenset({"a.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(_nf("a", rule_id="INJ-EVAL-PY", severity="high", path="a.py"),),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
        ),
        at=t0 + timedelta(seconds=2),
    )
    # Mark finding reopened first so unignore proves restoration to exact pre-ignored status
    finding = db_session.scalar(select(Finding).where(Finding.repository_id == repo.id))
    assert finding is not None
    finding.status = "reopened"
    db_session.commit()

    fid = str(finding.id)
    assert (
        logged_in_client.post(
            f"/api/v1/findings/{fid}/ignore", json={"reason": "  ok  "}
        ).status_code
        == 422
    )
    assert logged_in_client.post(f"/api/v1/findings/{fid}/unignore", json={}).status_code == 409

    # Missing CSRF -> 403
    no_csrf = make_client(app)
    no_csrf.cookies.update(logged_in_client.cookies)
    assert (
        no_csrf.post(f"/api/v1/findings/{fid}/ignore", json={"reason": "Valid reason"}).status_code
        == 403
    )

    ign = logged_in_client.post(
        f"/api/v1/findings/{fid}/ignore",
        json={"reason": "  False positive in test harness  "},
    )
    assert ign.status_code == 200
    ign_body = ign.json()
    assert ign_body["status"] == "ignored"
    assert ign_body["ignored_reason"] == "False positive in test harness"
    assert ign_body["history"][-1]["actor"] == "user"
    assert ign_body["history"][-1]["to_status"] == "ignored"

    assert (
        logged_in_client.post(
            f"/api/v1/findings/{fid}/ignore", json={"reason": "Already ignored"}
        ).status_code
        == 409
    )

    unign = logged_in_client.post(
        f"/api/v1/findings/{fid}/unignore", json={"reason": "Re-checking fix"}
    )
    assert unign.status_code == 200
    unign_body = unign.json()
    assert unign_body["status"] == "reopened"
    assert unign_body["ignored_reason"] is None
    assert unign_body["history"][-1]["actor"] == "user"
    assert unign_body["history"][-1]["from_status"] == "ignored"
    assert unign_body["history"][-1]["to_status"] == "reopened"

    audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.action.in_(
                    [AuditAction.FINDING_IGNORED.value, AuditAction.FINDING_UNIGNORED.value]
                ),
            )
        )
    )
    assert len(audits) == 2


def test_findings_carry_origin_scan_mode_and_commit(
    logged_in_client: TestClient, db_session: Session, default_org_id: uuid.UUID
) -> None:
    """Quick 261210-3ng: the UI labels findings first seen in an incremental (push) scan."""
    repo = _seed_repo(db_session, default_org_id, 940, html_url=None)
    t0 = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)
    scan = Scan(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        requested_mode="incremental",
        status=ScanState.PENDING.value,
        max_attempts=3,
    )
    db_session.add(scan)
    db_session.flush()
    lc.transition(scan, ScanState.RUNNING, at=t0)
    item = _nf("e", rule_id="INJ-EVAL-PY", severity="high", path="app.py")
    lc.complete(
        scan,
        ScanOutcome(
            effective_mode=ScanMode.INCREMENTAL,
            commit_sha=SHA_1,
            before_sha="b" * 40,
            fallback_reason=None,
            tree_paths=None,
            scanned_paths=frozenset({"app.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(item,),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
            commit_subject="feat: add <b>eval</b> endpoint",
        ),
        at=t0 + timedelta(seconds=1),
    )
    db_session.commit()

    listed = logged_in_client.get(f"/api/v1/findings?repository_id={repo.id}").json()["items"]
    assert len(listed) == 1
    origin = {
        "scan_mode": "incremental",
        "commit_sha": SHA_1,
        "commit_subject": "feat: add <b>eval</b> endpoint",
    }
    assert listed[0]["origin"] == origin
    detail = logged_in_client.get(f"/api/v1/findings/{listed[0]['id']}").json()
    assert detail["origin"] == origin
    scan_out = logged_in_client.get(f"/api/v1/scans/{scan.id}").json()
    assert scan_out["commit_subject"] == "feat: add <b>eval</b> endpoint"
