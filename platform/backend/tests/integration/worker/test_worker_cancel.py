"""Integration tests for worker cancellation, races, recovery, and test hold."""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.errors import ConflictError
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import Deadline
from aiscp.scans.models import Scan, ScanFileError, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.scans.service import ScanService
from aiscp.worker.pipeline import ScanInputs, ScanPipeline
from aiscp.worker.queue import JobQueue
from aiscp.worker.runner import ScanWorker
from tests.unit.gitsource.conftest import make_repo

SHA_1 = "1" * 40


def _settings(
    valid_env: dict[str, str],
    test_database_url: str,
    *,
    override_dir: Path,
    workdir_root: Path,
    hold_seconds: float = 0.0,
    lease_seconds: int = 10,
) -> Settings:
    override_dir.mkdir(parents=True, exist_ok=True)
    workdir_root.mkdir(parents=True, exist_ok=True)
    return load_settings(
        database_url=test_database_url,
        scan_clone_source_override_dir=override_dir,
        scan_workdir_root=workdir_root,
        scan_test_hold_seconds=hold_seconds,
        scan_lease_seconds=lease_seconds,
    )


def _trigger(
    factory: SessionFactory,
    settings: Settings,
    scope: Scope,
    repo_id: uuid.UUID,
) -> uuid.UUID:
    with factory() as session:
        res = ScanService(session, settings).trigger(scope, repo_id, mode=ScanMode.FULL)
        session.commit()
        return res.scan.id


def test_running_cancel_observed_and_preserves_findings(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_dir = tmp_path / "fixtures"
    workdir_root = tmp_path / "workdirs"
    settings = _settings(
        valid_env,
        test_database_url,
        override_dir=override_dir,
        workdir_root=workdir_root,
        lease_seconds=10,
    )
    scope, repo = committed_repository(name="cancel-run")
    bare, shas = make_repo(tmp_path / "r", [{"app.py": "eval(user_expr)\n"}], name="b.git")
    shutil.copytree(bare, override_dir / f"{repo.owner}__{repo.name}.git")

    # Seed an initial completed scan with 1 open finding so we prove cancel preserves findings
    s0_id = _trigger(committed_session_factory, settings, scope, repo.id)
    assert (
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-init",
            stop_event=threading.Event(),
        ).run_once()
        is True
    )

    # Trigger second scan and cancel it while the stub loops checking deadline.check()
    s1_id = _trigger(committed_session_factory, settings, scope, repo.id)
    started_ev = threading.Event()

    def polling_execute(
        self: ScanPipeline, inputs: ScanInputs, source: object, deadline: Deadline
    ) -> ScanOutcome:
        started_ev.set()
        for _ in range(200):
            deadline.check()
            time.sleep(0.05)
        raise AssertionError("cancel was never observed")

    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", polling_execute)
        worker = ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-poll",
            stop_event=threading.Event(),
        )
        t = threading.Thread(target=worker.run_once)
        t.start()
        assert started_ev.wait(timeout=5)
        with committed_session_factory() as session:
            req = ScanService(session, settings).request_cancel(scope, s1_id)
            assert req.outcome == "cancel_requested"
            session.commit()
        t.join(timeout=10)
        assert not t.is_alive()

    with committed_session_factory() as session:
        s1 = session.get(Scan, s1_id)
        repo_row = session.get(Repository, repo.id)
        findings = list(session.scalars(select(Finding).where(Finding.repository_id == repo.id)))
        errs = list(session.scalars(select(ScanFileError).where(ScanFileError.scan_id == s1_id)))
        assert s1 is not None
        assert repo_row is not None
        assert s1.status == ScanState.CANCELLED.value
        assert s1.finished_at is not None
        assert s1.findings_count is None
        assert s1.failure_code is None
        assert errs == []
        assert len(findings) == 1
        assert findings[0].status == "open"
        assert repo_row.last_scan_status == "cancelled"
        assert repo_row.last_scanned_sha == shas[0]
        assert (
            session.scalar(
                select(AuditEvent).where(
                    AuditEvent.target_id == str(s1_id),
                    AuditEvent.action == AuditAction.SCAN_CANCELLED.value,
                )
            )
            is not None
        )
        _ = s0_id


def test_cancel_races_crash_recovery_shutdown_and_test_hold(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_dir = tmp_path / "fixtures"
    workdir_root = tmp_path / "workdirs"
    settings = _settings(
        valid_env,
        test_database_url,
        override_dir=override_dir,
        workdir_root=workdir_root,
        hold_seconds=0.0,
        lease_seconds=10,
    )
    scope, repo = committed_repository(name="cancel-races")
    bare, _ = make_repo(tmp_path / "r", [{"app.py": "eval(x)\n"}], name="b.git")
    shutil.copytree(bare, override_dir / f"{repo.owner}__{repo.name}.git")

    # (a) Cancel vs complete race: cancel committed after pipeline.execute returns, before finalize
    s_race_a = _trigger(committed_session_factory, settings, scope, repo.id)

    def complete_but_cancelled_before_finalize(
        self: ScanPipeline, inputs: ScanInputs, source: object, deadline: Deadline
    ) -> ScanOutcome:
        with committed_session_factory() as s_inner:
            ScanService(s_inner, settings).request_cancel(scope, s_race_a)
            s_inner.commit()
        return ScanOutcome(
            effective_mode=ScanMode.FULL,
            commit_sha=SHA_1,
            before_sha=None,
            fallback_reason=None,
            tree_paths=frozenset({"app.py"}),
            scanned_paths=frozenset({"app.py"}),
            deleted_paths=frozenset(),
            active_rule_ids=frozenset({"INJ-EVAL-PY"}),
            findings=(
                NormalizedFinding(
                    fingerprint="e" * 64,
                    rule_id="INJ-EVAL-PY",
                    rule_name="Eval",
                    category="injection",
                    cwe="CWE-94",
                    severity="critical",
                    scanner=SCANNER_NAME,
                    file_path="app.py",
                    line=1,
                    end_line=1,
                    description="May indicate eval.",
                    evidence="eval(x)",
                    remediation="Avoid eval.",
                ),
            ),
            file_errors=(),
            files_skipped=0,
            engine_version="1.0.0",
            ruleset_hash="h" * 64,
            config_snapshot={},
        )

    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", complete_but_cancelled_before_finalize)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-race-a",
            stop_event=threading.Event(),
        ).run_once()
    with committed_session_factory() as session:
        ra = session.get(Scan, s_race_a)
        assert ra is not None
        assert ra.status == ScanState.CANCELLED.value
        assert ra.findings_count is None
        assert list(session.scalars(select(Finding).where(Finding.repository_id == repo.id))) == []

    # (b) Complete wins first -> subsequent request_cancel raises ConflictError
    s_race_b = _trigger(committed_session_factory, settings, scope, repo.id)
    assert (
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-race-b",
            stop_event=threading.Event(),
        ).run_once()
        is True
    )
    with committed_session_factory() as session, pytest.raises(ConflictError):
        ScanService(session, settings).request_cancel(scope, s_race_b)

    # Crash after cancel requested -> next worker recovers directly to cancelled
    t0 = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    s_crash_can = _trigger(committed_session_factory, settings, scope, repo.id)
    claimed_c = JobQueue(committed_session_factory, settings, "w-dead", clock=lambda: t0).claim()
    assert claimed_c is not None
    with committed_session_factory() as session:
        ScanService(session, settings, clock=lambda: t0).request_cancel(scope, s_crash_can)
        session.commit()

    def forbid_execute(*args: object, **kwargs: object) -> ScanOutcome:
        raise AssertionError("pipeline must not run for crashed cancelled scan")

    t_exp = t0 + timedelta(seconds=settings.scan_lease_seconds + 2)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", forbid_execute)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-recover",
            stop_event=threading.Event(),
            clock=lambda: t_exp,
        ).run_once()
    with committed_session_factory() as session:
        rc = session.get(Scan, s_crash_can)
        assert rc is not None
        assert rc.status == ScanState.CANCELLED.value

    # Hold interval test: scan_test_hold_seconds=2 cancels promptly during hold
    hold_settings = _settings(
        valid_env,
        test_database_url,
        override_dir=override_dir,
        workdir_root=workdir_root,
        hold_seconds=2.0,
        lease_seconds=10,
    )
    s_hold = _trigger(committed_session_factory, hold_settings, scope, repo.id)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", forbid_execute)
        w_hold = ScanWorker(
            hold_settings,
            committed_session_factory,
            pipeline=ScanPipeline(hold_settings),
            worker_id="w-hold",
            stop_event=threading.Event(),
        )
        t_hold = threading.Thread(target=w_hold.run_once)
        t_hold.start()
        time.sleep(0.15)
        with committed_session_factory() as session:
            ScanService(session, hold_settings).request_cancel(scope, s_hold)
            session.commit()
        t_hold.join(timeout=5)
        assert not t_hold.is_alive()
    with committed_session_factory() as session:
        rh = session.get(Scan, s_hold)
        assert rh is not None
        assert rh.status == ScanState.CANCELLED.value
