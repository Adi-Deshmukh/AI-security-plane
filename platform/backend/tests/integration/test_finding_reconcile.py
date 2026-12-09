"""Integration tests for FindingReconciler lifecycle rules."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.findings.models import Finding, FindingHistory, FindingStatus, Severity
from aiscp.findings.reconcile import FindingReconciler
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import SEVERITY_ORDER, SeverityName
from aiscp.scans.models import Scan, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome

SHA_1 = "1" * 40
SHA_2 = "2" * 40
SHA_3 = "3" * 40


def _nf(
    fp_char: str,
    *,
    rule_id: str = "INJ-EVAL-PY",
    file_path: str = "app.py",
    line: int = 10,
    severity: SeverityName = "high",
    evidence: str = "eval(x)",
) -> NormalizedFinding:
    return NormalizedFinding(
        fingerprint=fp_char * 64,
        rule_id=rule_id,
        rule_name=rule_id,
        category="injection",
        cwe="CWE-94",
        severity=severity,
        scanner=SCANNER_NAME,
        file_path=file_path,
        line=line,
        end_line=line,
        description="May indicate dynamic eval.",
        evidence=evidence,
        remediation="Avoid eval.",
    )


def _outcome(
    *,
    mode: ScanMode = ScanMode.FULL,
    commit_sha: str = SHA_1,
    tree_paths: frozenset[str] | None = frozenset({"app.py", "other.py"}),
    scanned_paths: frozenset[str] = frozenset({"app.py", "other.py"}),
    deleted_paths: frozenset[str] = frozenset(),
    active_rule_ids: frozenset[str] = frozenset({"INJ-EVAL-PY", "CRY-MD5"}),
    findings: tuple[NormalizedFinding, ...] = (),
) -> ScanOutcome:
    return ScanOutcome(
        effective_mode=mode,
        commit_sha=commit_sha,
        before_sha=None,
        fallback_reason=None,
        tree_paths=tree_paths,
        scanned_paths=scanned_paths,
        deleted_paths=deleted_paths,
        active_rule_ids=active_rule_ids,
        findings=findings,
        file_errors=(),
        files_skipped=0,
        engine_version="1.0.0",
        ruleset_hash="r" * 64,
        config_snapshot={},
    )


def _setup_repo(session: Session, org_id: uuid.UUID, num: int) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"rec-{num}",
        full_name=f"acme/rec-{num}",
        clone_url=f"https://github.com/acme/rec-{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    session.add(repo)
    session.flush()
    return repo


def _make_scan(session: Session, repo: Repository, mode: ScanMode = ScanMode.FULL) -> Scan:
    scan = Scan(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        requested_mode=mode.value,
        status=ScanState.COMPLETED.value,
        finished_at=datetime.now(UTC),
        max_attempts=3,
    )
    session.add(scan)
    session.flush()
    return scan


def test_severity_vocabulary_parity() -> None:
    assert set(SEVERITY_ORDER) == {s.value for s in Severity}


def test_full_scan_reconcile_open_shifted_fixed_removed_reopened_and_ignored(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _setup_repo(db_session, default_org_id, 501)
    reconciler = FindingReconciler(db_session)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)

    # Scan 1: 3 new open findings
    s1 = _make_scan(db_session, repo)
    f1 = _nf("a", file_path="app.py", line=5, severity="high")
    f2 = _nf("b", rule_id="CRY-MD5", file_path="crypto.py", line=12, severity="medium")
    f3 = _nf("c", file_path="gone.py", line=3, severity="critical")
    c1 = reconciler.apply(
        s1,
        _outcome(
            tree_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            scanned_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            findings=(f1, f2, f3),
        ),
        at=t0,
    )
    assert c1.new == 3
    assert c1.observed == 3
    assert c1.by_severity["high"] == 1
    assert c1.by_severity["medium"] == 1
    assert c1.by_severity["critical"] == 1

    # Mark f2 manually ignored (machine never touches ignored!)
    row_b = db_session.scalar(select(Finding).where(Finding.fingerprint == "b" * 64))
    assert row_b is not None
    row_b.status = FindingStatus.IGNORED.value
    row_b.ignored_reason = "Accepted in test"
    row_b.status_changed_at = t0 + timedelta(minutes=1)
    db_session.flush()

    # Scan 2: f1 shifted line + updated severity/evidence; f2 stays ignored; gone.py deleted.
    s2 = _make_scan(db_session, repo)
    f1_shifted = _nf("a", file_path="app.py", line=25, severity="critical", evidence="eval(y)")
    c2 = reconciler.apply(
        s2,
        _outcome(
            commit_sha=SHA_2,
            tree_paths=frozenset({"app.py", "crypto.py"}),
            scanned_paths=frozenset({"app.py", "crypto.py"}),
            findings=(f1_shifted, f2),
        ),
        at=t0 + timedelta(minutes=5),
    )
    assert (c2.new, c2.fixed, c2.reopened, c2.removed, c2.observed) == (0, 0, 0, 1, 2)

    row_a = db_session.scalar(select(Finding).where(Finding.fingerprint == "a" * 64))
    row_c = db_session.scalar(select(Finding).where(Finding.fingerprint == "c" * 64))
    assert row_a is not None
    assert row_c is not None
    assert row_a.line == 25
    assert row_a.severity == "critical"
    assert row_a.evidence == "eval(y)"
    assert row_a.last_seen_scan_id == s2.id
    assert row_a.first_seen_scan_id == s1.id
    assert row_b.status == FindingStatus.IGNORED.value
    assert row_b.status_changed_at == t0 + timedelta(minutes=1)
    assert row_c.status == FindingStatus.REMOVED.value

    # Scan 3: disabled rule (INJ-EVAL-PY) and skipped file never mark findings fixed.
    s3 = _make_scan(db_session, repo)
    c3 = reconciler.apply(
        s3,
        _outcome(
            commit_sha=SHA_2,
            tree_paths=frozenset({"app.py", "crypto.py"}),
            scanned_paths=frozenset({"app.py", "crypto.py"}),
            active_rule_ids=frozenset({"CRY-MD5"}),
            findings=(),
        ),
        at=t0 + timedelta(minutes=10),
    )
    assert (c3.fixed, c3.removed) == (0, 0)
    assert row_a.status == FindingStatus.OPEN.value
    # f2 unseen while ignored -> still ignored!
    assert row_b.status == FindingStatus.IGNORED.value

    s3_skip = _make_scan(db_session, repo)
    c3_skip = reconciler.apply(
        s3_skip,
        _outcome(
            commit_sha=SHA_2,
            tree_paths=frozenset({"app.py", "crypto.py"}),
            scanned_paths=frozenset({"crypto.py"}),  # app.py skipped/errored
            findings=(),
        ),
        at=t0 + timedelta(minutes=11),
    )
    assert c3_skip.fixed == 0
    assert row_a.status == FindingStatus.OPEN.value

    # Scan 4: app.py scanned cleanly with rule active and f1 gone -> fixed; f3 -> reopened.
    s4 = _make_scan(db_session, repo)
    c4 = reconciler.apply(
        s4,
        _outcome(
            commit_sha=SHA_3,
            tree_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            scanned_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            findings=(f3,),
        ),
        at=t0 + timedelta(minutes=15),
    )
    assert (c4.fixed, c4.reopened) == (1, 1)
    assert row_a.status == FindingStatus.FIXED.value
    assert row_c.status == FindingStatus.REOPENED.value

    # Scan 5: f1 re-appears -> reopened; f3 disappears in scanned file -> fixed
    s5 = _make_scan(db_session, repo)
    c5 = reconciler.apply(
        s5,
        _outcome(
            commit_sha=SHA_3,
            tree_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            scanned_paths=frozenset({"app.py", "crypto.py", "gone.py"}),
            findings=(f1,),
        ),
        at=t0 + timedelta(minutes=20),
    )
    assert (c5.fixed, c5.reopened) == (1, 1)
    assert row_a.status == FindingStatus.REOPENED.value
    assert row_c.status == FindingStatus.FIXED.value

    # Worker never wrote any FindingHistory setting or clearing ignored
    ignored_hist = list(
        db_session.scalars(
            select(FindingHistory).where(
                FindingHistory.organization_id == default_org_id,
                (FindingHistory.from_status == "ignored") | (FindingHistory.to_status == "ignored"),
            )
        )
    )
    assert ignored_hist == []


def test_incremental_scan_reconcile_leaves_unchanged_untouched(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _setup_repo(db_session, default_org_id, 502)
    reconciler = FindingReconciler(db_session)

    s1 = _make_scan(db_session, repo)
    reconciler.apply(
        s1,
        _outcome(
            tree_paths=frozenset({"stay.py", "changed.py", "del.py"}),
            scanned_paths=frozenset({"stay.py", "changed.py", "del.py"}),
            findings=(
                _nf("1", file_path="stay.py"),
                _nf("2", file_path="changed.py"),
                _nf("3", file_path="del.py"),
            ),
        ),
    )

    s2 = _make_scan(db_session, repo, mode=ScanMode.INCREMENTAL)
    counts = reconciler.apply(
        s2,
        _outcome(
            mode=ScanMode.INCREMENTAL,
            commit_sha=SHA_2,
            tree_paths=None,
            scanned_paths=frozenset({"changed.py"}),
            deleted_paths=frozenset({"del.py"}),
            findings=(_nf("4", file_path="changed.py"),),
        ),
    )
    assert (counts.new, counts.fixed, counts.removed, counts.observed) == (1, 1, 1, 1)

    stay = db_session.scalar(select(Finding).where(Finding.fingerprint == "1" * 64))
    ch = db_session.scalar(select(Finding).where(Finding.fingerprint == "2" * 64))
    dl = db_session.scalar(select(Finding).where(Finding.fingerprint == "3" * 64))
    nw = db_session.scalar(select(Finding).where(Finding.fingerprint == "4" * 64))
    assert stay is not None
    assert ch is not None
    assert dl is not None
    assert nw is not None
    assert stay.status == FindingStatus.OPEN.value
    assert ch.status == FindingStatus.FIXED.value
    assert dl.status == FindingStatus.REMOVED.value
    assert nw.status == FindingStatus.OPEN.value


# --- Hybrid LLM-led scanner reconcile rules (quick task 261209-0o7) ----------------------------


def _llm_nf(fp_char: str, *, key_char: str, file_path: str = "app.py") -> NormalizedFinding:
    return dataclasses.replace(
        _nf(fp_char, rule_id="llm:CWE-89", file_path=file_path),
        scanner=LLM_SCANNER_NAME,
        evidence_key=key_char * 64,
    )


def _history(session: Session, finding_id: uuid.UUID) -> list[tuple[str | None, str]]:
    rows = session.scalars(
        select(FindingHistory)
        .where(FindingHistory.finding_id == finding_id)
        .order_by(FindingHistory.id)
    )
    return [(r.from_status, r.to_status) for r in rows]


def _row(session: Session, repo: Repository, fp_char: str) -> Finding:
    return session.scalars(
        select(Finding).where(Finding.repository_id == repo.id, Finding.fingerprint == fp_char * 64)
    ).one()


def test_llm_finding_fixed_only_when_evidence_line_disappears(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _setup_repo(db_session, default_org_id, 9101)
    reconciler = FindingReconciler(db_session)
    t0 = datetime.now(UTC)

    reconciler.apply(
        _make_scan(db_session, repo),
        _outcome(
            findings=(_llm_nf("a", key_char="e"), _llm_nf("b", key_char="f", file_path="other.py"))
        ),
        at=t0,
    )
    a = _row(db_session, repo, "a")
    assert a.status == FindingStatus.OPEN.value
    assert a.evidence_key == "e" * 64
    assert a.scanner == LLM_SCANNER_NAME

    # Scan 2: the model did not re-report either finding. app.py still contains the evidence
    # line (stays OPEN, no history); other.py no longer does (FIXED).
    reconciler.apply(
        _make_scan(db_session, repo),
        dataclasses.replace(
            _outcome(commit_sha=SHA_2),
            llm_present_line_keys={
                "app.py": frozenset({"e" * 64, "0" * 64}),
                "other.py": frozenset({"0" * 64}),
            },
        ),
        at=t0 + timedelta(minutes=1),
    )
    db_session.refresh(a)
    b = _row(db_session, repo, "b")
    assert a.status == FindingStatus.OPEN.value
    assert _history(db_session, a.id) == [(None, "open")]
    assert b.status == FindingStatus.FIXED.value
    assert _history(db_session, b.id) == [(None, "open"), ("open", "fixed")]

    # Scan 3: app.py deleted -> REMOVED (unchanged rule).
    reconciler.apply(
        _make_scan(db_session, repo),
        _outcome(
            commit_sha=SHA_3,
            tree_paths=frozenset({"other.py"}),
            scanned_paths=frozenset({"other.py"}),
        ),
        at=t0 + timedelta(minutes=2),
    )
    db_session.refresh(a)
    assert a.status == FindingStatus.REMOVED.value


def test_llm_finding_untouched_when_file_not_scanned(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _setup_repo(db_session, default_org_id, 9102)
    reconciler = FindingReconciler(db_session)
    reconciler.apply(_make_scan(db_session, repo), _outcome(findings=(_llm_nf("c", key_char="e"),)))
    reconciler.apply(
        _make_scan(db_session, repo),
        _outcome(commit_sha=SHA_2, scanned_paths=frozenset({"other.py"})),
    )
    assert _row(db_session, repo, "c").status == FindingStatus.OPEN.value


def test_hint_fingerprints_leave_regex_findings_untouched(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _setup_repo(db_session, default_org_id, 9103)
    reconciler = FindingReconciler(db_session)
    reconciler.apply(
        _make_scan(db_session, repo),
        _outcome(findings=(_nf("d"), _nf("9", rule_id="CRY-MD5", line=20, evidence="md5(x)"))),
    )
    d = _row(db_session, repo, "d")
    nine = _row(db_session, repo, "9")

    # Scan 2: the LLM confirmed/rejected hint "d" (not observed as regex); "9" simply vanished.
    reconciler.apply(
        _make_scan(db_session, repo),
        dataclasses.replace(_outcome(commit_sha=SHA_2), hint_fingerprints=frozenset({"d" * 64})),
    )
    db_session.refresh(d)
    db_session.refresh(nine)
    assert d.status == FindingStatus.OPEN.value
    assert _history(db_session, d.id) == [(None, "open")]
    # Regex rule unchanged: not observed in a scanned file under an active rule -> FIXED.
    assert nine.status == FindingStatus.FIXED.value


def test_llm_finding_not_fixed_when_path_has_no_line_keys(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    """Review IN-05: a scanned path without line keys is unknown, not absent."""
    repo = _setup_repo(db_session, default_org_id, 9104)
    reconciler = FindingReconciler(db_session)
    reconciler.apply(_make_scan(db_session, repo), _outcome(findings=(_llm_nf("5", key_char="e"),)))
    # app.py is scanned, but its line keys were not collected (e.g. unignored mid-scan).
    reconciler.apply(
        _make_scan(db_session, repo),
        dataclasses.replace(_outcome(commit_sha=SHA_2), llm_present_line_keys={}),
    )
    row = _row(db_session, repo, "5")
    assert row.status == FindingStatus.OPEN.value
    assert _history(db_session, row.id) == [(None, "open")]


def test_rejected_hint_regex_finding_is_observed_and_reopens(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    """Review CR-03: a regex finding the LLM called a false positive still follows its lifecycle."""
    repo = _setup_repo(db_session, default_org_id, 9105)
    reconciler = FindingReconciler(db_session)
    reconciler.apply(_make_scan(db_session, repo), _outcome(findings=(_nf("6"),)))
    # Scan 2: the vulnerable line was removed -> FIXED.
    reconciler.apply(_make_scan(db_session, repo), _outcome(commit_sha=SHA_2))
    six = _row(db_session, repo, "6")
    assert six.status == FindingStatus.FIXED.value
    # Scan 3: it regressed; the LLM rejected the hint, so the stage emits the regex finding with
    # an AI triage note (not in hint_fingerprints). It must be REOPENED, not frozen.
    annotated = dataclasses.replace(
        _nf("6"), description=_nf("6").description + "\n\nAI triage: likely false positive"
    )
    reconciler.apply(
        _make_scan(db_session, repo), _outcome(commit_sha=SHA_3, findings=(annotated,))
    )
    db_session.refresh(six)
    assert six.status == FindingStatus.REOPENED.value
    assert six.description.endswith("AI triage: likely false positive")
