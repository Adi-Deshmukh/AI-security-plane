"""API tests for JSON and Markdown scan report endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from aiscp.ai.types import AiScanSummary, AiStatus
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome

SHA_1 = "1" * 40
SHA_2 = "2" * 40


def _seed_repo(db: Session, org_id: uuid.UUID, num: int) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"rep-{num}",
        full_name=f"acme/rep-{num}",
        clone_url=f"https://github.com/acme/rep-{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    db.add(repo)
    db.flush()
    return repo


def _nf(
    fp_char: str, *, file_path: str, evidence: str, rule_id: str = "INJ-EVAL-PY"
) -> NormalizedFinding:
    return NormalizedFinding(
        fingerprint=fp_char * 64,
        rule_id=rule_id,
        rule_name=rule_id,
        category="injection",
        cwe="CWE-94",
        severity="critical",
        scanner=SCANNER_NAME,
        file_path=file_path,
        line=12,
        end_line=12,
        description="Pattern <may> indicate | danger",
        evidence=evidence,
        remediation="Avoid dynamic evaluation.",
    )


def test_reports_latest_partial_failed_cancelled_and_markdown_sanitization(
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, 920)
    t0 = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)

    # Older completed scan (seen finding 'a')
    r1 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    s1 = db_session.get(Scan, uuid.UUID(r1.json()["scan"]["id"]))
    assert s1 is not None
    lc.transition(s1, ScanState.RUNNING, at=t0)
    lc.complete(
        s1,
        ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_1,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"a.py", "b.py"}),
            scanned_paths=frozenset({"a.py", "b.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(_nf("a", file_path="a.py", evidence="eval(x)"),),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
        ),
        at=t0 + timedelta(seconds=5),
    )

    # Latest completed scan (fixes 'a'; 'b' carries triple backticks + XSS chars in evidence)
    r2 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    s2 = db_session.get(Scan, uuid.UUID(r2.json()["scan"]["id"]))
    assert s2 is not None
    lc.transition(s2, ScanState.RUNNING, at=t0 + timedelta(seconds=10))
    nasty_evidence = 'eval("```<script>alert(1)</script>|pipe```")'
    lc.complete(
        s2,
        ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_2,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"a.py", "b|c.py"}),
            scanned_paths=frozenset({"a.py", "b|c.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(_nf("b", file_path="b|c.py", evidence=nasty_evidence),),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
        ),
        at=t0 + timedelta(seconds=15),
    )

    # Failed scan
    r3 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    s3 = db_session.get(Scan, uuid.UUID(r3.json()["scan"]["id"]))
    assert s3 is not None
    lc.transition(s3, ScanState.RUNNING, at=t0 + timedelta(seconds=20))
    lc.fail(s3, ScanFailureCode.GIT_FAILED, at=t0 + timedelta(seconds=22))

    # Cancelled scan
    r4 = logged_in_client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    s4_id = r4.json()["scan"]["id"]
    assert logged_in_client.post(f"/api/v1/scans/{s4_id}/cancel").status_code == 200
    db_session.flush()
    db_session.commit()

    # Latest completed JSON report
    rep2 = logged_in_client.get(f"/api/v1/scans/{s2.id}/report?format=json").json()
    assert rep2["report_version"] == 1
    # Quick task 261209-0o7: kind is derived from what the AI stage actually did.
    assert rep2["scanner"]["kind"] == "regex pattern rules (AI analysis did not run)"
    assert rep2["scan"]["ai_analysis"]["status"] == "not_configured"
    assert rep2["findings_complete"] is True
    assert rep2["summary"]["findings"] == 1
    assert rep2["summary"]["fixed"] == 1
    # Includes both observed ('b') and fixed ('a') findings
    assert {f["status"] for f in rep2["findings"]} == {"open", "fixed"}

    # Markdown report checks dynamic backtick fences & escaped table cells
    md2 = logged_in_client.get(f"/api/v1/scans/{s2.id}/report?format=markdown")
    assert md2.status_code == 200
    assert md2.headers["content-type"].startswith("text/markdown")
    assert f'filename="aiscp-scan-{s2.id}.md"' in md2.headers["content-disposition"]
    assert "regex pattern-rule engine (not semantic analysis)" in md2.text
    assert "AI analysis did not run: no AI provider or API key is configured." in md2.text
    assert "````text" in md2.text  # 4-backtick fence wraps 3-backtick evidence cleanly
    assert "Pattern &lt;may&gt; indicate \\| danger" in md2.text
    assert "b\\|c.py" in md2.text

    # Older completed scan JSON report is partial
    rep1 = logged_in_client.get(f"/api/v1/scans/{s1.id}/report?format=json").json()
    assert rep1["findings_complete"] is False
    assert "newer scan" in rep1["findings_note"]
    assert rep1["summary"]["findings"] == 1

    # Failed scan JSON report
    rep3 = logged_in_client.get(f"/api/v1/scans/{s3.id}/report?format=json").json()
    assert rep3["summary"] is None
    assert rep3["findings"] == []
    assert rep3["findings_complete"] is False

    # Cancelled scan JSON and Markdown report
    rep4 = logged_in_client.get(f"/api/v1/scans/{s4_id}/report?format=json").json()
    assert rep4["summary"] is None
    assert rep4["findings"] == []
    assert rep4["findings_complete"] is False
    assert "cancelled before it finished" in rep4["findings_note"]
    assert rep4["scan"]["cancelled_by_email"]

    md4 = logged_in_client.get(f"/api/v1/scans/{s4_id}/report?format=markdown")
    assert md4.status_code == 200
    assert "cancelled before it finished" in md4.text


def _complete_with_ai(
    client: TestClient, db: Session, repo: Repository, ai: AiScanSummary, at: datetime
) -> Scan:
    resp = client.post(f"/api/v1/repositories/{repo.id}/scans", json={"mode": "full"})
    scan = db.get(Scan, uuid.UUID(resp.json()["scan"]["id"]))
    assert scan is not None
    lc = ScanLifecycle(db, clock=lambda: at)
    lc.transition(scan, ScanState.RUNNING, at=at)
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
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
            ai=ai,
            scanner_label="aiscp-llm+aiscp-pattern-rules" if ai.files_analyzed else SCANNER_NAME,
        ),
        at=at + timedelta(seconds=1),
    )
    db.flush()
    db.commit()
    return scan


def test_report_kind_and_ai_line_follow_ai_summary(
    logged_in_client: TestClient,
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    """Quick task 261209-0o7: honest scanner kind, footer and AI analysis line."""
    repo = _seed_repo(db_session, default_org_id, 921)
    t0 = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    ran = _complete_with_ai(
        logged_in_client,
        db_session,
        repo,
        AiScanSummary(
            status=AiStatus.RAN,
            provider="openai",
            model="gpt|<x>",
            prompt_version="2026-12-09.1",
            files_analyzed=12,
        ),
        t0,
    )
    rep = logged_in_client.get(f"/api/v1/scans/{ran.id}/report?format=json").json()
    assert rep["scanner"]["kind"] == "hybrid llm + pattern rules"
    assert rep["scan"]["ai_analysis"]["files_analyzed"] == 12
    md = logged_in_client.get(f"/api/v1/scans/{ran.id}/report?format=markdown").text
    assert "hybrid scanner" in md
    assert "regex pattern-rule engine (not semantic analysis)" not in md
    assert r"AI analysis: openai/gpt\|&lt;x&gt;, 12 files (prompt 2026-12-09.1)" in md

    # auth_failed after some files were analyzed is still labelled hybrid.
    partial_auth = _complete_with_ai(
        logged_in_client,
        db_session,
        repo,
        AiScanSummary(
            status=AiStatus.AUTH_FAILED,
            provider="anthropic",
            model="claude-x",
            prompt_version="2026-12-09.1",
            files_analyzed=3,
            files_failed=5,
            notices=("AI provider rejected the API key; remaining files were not analyzed by AI.",),
        ),
        t0 + timedelta(minutes=1),
    )
    rep = logged_in_client.get(f"/api/v1/scans/{partial_auth.id}/report?format=json").json()
    assert rep["scanner"]["kind"] == "hybrid llm + pattern rules"
    md = logged_in_client.get(f"/api/v1/scans/{partial_auth.id}/report?format=markdown").text
    assert "AI provider rejected the API key" in md

    # auth_failed before any file was analyzed is regex-only.
    none_auth = _complete_with_ai(
        logged_in_client,
        db_session,
        repo,
        AiScanSummary.not_run(AiStatus.AUTH_FAILED),
        t0 + timedelta(minutes=2),
    )
    rep = logged_in_client.get(f"/api/v1/scans/{none_auth.id}/report?format=json").json()
    assert rep["scanner"]["kind"] == "regex pattern rules (AI analysis did not run)"
    md = logged_in_client.get(f"/api/v1/scans/{none_auth.id}/report?format=markdown").text
    assert "regex pattern-rule engine (not semantic analysis)" in md
