"""Integration tests for ScanWorker end-to-end execution, recovery, timeouts, and PAT isolation."""

from __future__ import annotations

import io
import shutil
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.logging import configure_logging
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.gitsource.runner import GitCommandError
from aiscp.repositories.models import Repository
from aiscp.scanner.types import Deadline, ScanAborted
from aiscp.scans.lifecycle import FAILURE_MESSAGES
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.service import ScanService
from aiscp.settings.service import CredentialService
from aiscp.worker.pipeline import ScanInputs, ScanPipeline
from aiscp.worker.runner import ScanWorker
from aiscp.worker.sources import PipelineFailure
from tests.unit.gitsource.conftest import make_repo

CANARY_AWS = "AKIACANARYTEST000001"
CANARY_PAT = "ghp_CANARYPAT0000000000000000000000000000"


def _rmtree_git(path: Path) -> None:
    def _onexc(func: Callable[[str], object], p: str, _exc: BaseException) -> None:
        Path(p).chmod(0o700)
        func(p)

    shutil.rmtree(path, onexc=_onexc)


def _settings_for_override(
    valid_env: dict[str, str],
    test_database_url: str,
    *,
    override_dir: Path | None,
    workdir_root: Path,
    max_attempts: int = 2,
    lease_seconds: int = 30,
) -> Settings:
    workdir_root.mkdir(parents=True, exist_ok=True)
    if override_dir is not None:
        override_dir.mkdir(parents=True, exist_ok=True)
    return load_settings(
        database_url=test_database_url,
        scan_workdir_root=workdir_root,
        scan_clone_source_override_dir=override_dir,
        scan_max_attempts=max_attempts,
        scan_lease_seconds=lease_seconds,
    )


def _trigger(
    factory: SessionFactory,
    settings: Settings,
    scope: Scope,
    repo_id: uuid.UUID,
    mode: ScanMode = ScanMode.FULL,
) -> uuid.UUID:
    with factory() as session:
        res = ScanService(session, settings).trigger(scope, repo_id, mode=mode)
        session.commit()
        return res.scan.id


def test_worker_full_incremental_and_fallback_with_override_fixture(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    override_dir = tmp_path / "fixtures"
    workdir_root = tmp_path / "workdirs"
    settings = _settings_for_override(
        valid_env,
        test_database_url,
        override_dir=override_dir,
        workdir_root=workdir_root,
    )
    scope, repo = committed_repository(name="worker-app")

    bare, shas = make_repo(
        tmp_path,
        [
            {"app.py": "eval(user_expr)\n", "secret.py": f'AWS = "{CANARY_AWS}"\n'},
        ],
        name="bare_tmp.git",
    )
    fixture_target = override_dir / f"{repo.owner}__{repo.name}.git"
    bare.rename(fixture_target)

    # 1. Full scan
    s1_id = _trigger(committed_session_factory, settings, scope, repo.id, ScanMode.FULL)
    stop = threading.Event()
    worker = ScanWorker(
        settings,
        committed_session_factory,
        pipeline=ScanPipeline(settings),
        worker_id="w-1",
        stop_event=stop,
    )
    assert worker.run_once() is True
    assert worker.run_once() is False

    with committed_session_factory() as session:
        s1 = session.get(Scan, s1_id)
        repo_row = session.get(Repository, repo.id)
        findings = list(session.scalars(select(Finding).where(Finding.repository_id == repo.id)))
        assert s1 is not None
        assert repo_row is not None
        assert s1.status == ScanState.COMPLETED.value
        assert s1.findings_count == 2
        assert s1.new_count == 2
        assert repo_row.last_scan_status == "completed"
        assert repo_row.last_scanned_sha == shas[0]
        assert len(findings) == 2
        assert all(CANARY_AWS not in f.evidence for f in findings)
        assert (
            session.scalar(
                select(AuditEvent).where(
                    AuditEvent.target_id == str(s1_id),
                    AuditEvent.action == AuditAction.SCAN_COMPLETED.value,
                )
            )
            is not None
        )

    # 2. Push second & third commit (delete secret.py, fix app.py, add new.py) -> incremental scan
    fixture_target_2, shas2 = make_repo(
        tmp_path / "v2",
        [
            {"app.py": "eval(user_expr)\n", "secret.py": f'AWS = "{CANARY_AWS}"\n'},
            {
                "app.py": "safe_call(x)\n",
                "secret.py": None,
                "new.py": "import pickle\npickle.loads(x)\n",
            },
        ],
        name=f"{repo.owner}__{repo.name}.git",
    )
    # Seed v2 with a shared parent so setting last_scanned_sha triggers incremental scan.
    _rmtree_git(fixture_target)
    shutil.copytree(fixture_target_2, fixture_target)
    with committed_session_factory() as session:
        r_upd = session.get(Repository, repo.id)
        assert r_upd is not None
        r_upd.last_scanned_sha = shas2[0]
        session.commit()

    s2_id = _trigger(committed_session_factory, settings, scope, repo.id, ScanMode.INCREMENTAL)
    assert worker.run_once() is True
    with committed_session_factory() as session:
        s2 = session.get(Scan, s2_id)
        assert s2 is not None
        assert s2.status == ScanState.COMPLETED.value
        assert s2.mode == ScanMode.INCREMENTAL.value
        assert s2.commit_sha == shas2[1]
        assert s2.fixed_count == 1
        assert s2.removed_count == 1
        assert s2.new_count == 1

    # 3. Force-pushed divergent repo (previous SHA missing) -> incremental falls back to full
    alt_bare, _alt_shas = make_repo(
        tmp_path / "alt",
        [{"clean.py": "print('clean')\n"}],
        name="alt.git",
    )
    _rmtree_git(fixture_target)
    shutil.copytree(alt_bare, fixture_target)
    s3_id = _trigger(committed_session_factory, settings, scope, repo.id, ScanMode.INCREMENTAL)
    assert worker.run_once() is True
    with committed_session_factory() as session:
        s3 = session.get(Scan, s3_id)
        assert s3 is not None
        assert s3.status == ScanState.COMPLETED.value
        assert s3.mode == ScanMode.FULL.value
        assert s3.fallback_reason is not None
        assert list(workdir_root.iterdir()) == []


def test_worker_failure_modes_crash_recovery_timeout_lease_loss_and_pat_canary(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_dir = tmp_path / "fixtures"
    workdir_root = tmp_path / "workdirs"
    settings = _settings_for_override(
        valid_env,
        test_database_url,
        override_dir=override_dir,
        workdir_root=workdir_root,
        max_attempts=2,
        lease_seconds=10,
    )

    # 1. Missing PAT when no override is configured -> token_missing
    no_ovr_settings = _settings_for_override(
        valid_env, test_database_url, override_dir=None, workdir_root=workdir_root
    )
    scope, repo_no_tok = committed_repository(name="no-tok")
    s_notok = _trigger(committed_session_factory, no_ovr_settings, scope, repo_no_tok.id)
    assert (
        ScanWorker(
            no_ovr_settings,
            committed_session_factory,
            pipeline=ScanPipeline(no_ovr_settings),
            worker_id="w-notok",
            stop_event=threading.Event(),
        ).run_once()
        is True
    )
    with committed_session_factory() as session:
        row = session.get(Scan, s_notok)
        assert row is not None
        assert row.status == ScanState.FAILED.value
        assert row.failure_code == ScanFailureCode.TOKEN_MISSING.value

    # 2. Missing fixture repo -> git_not_found; crash message redacted via engine_error
    _, repo_err = committed_repository(name="err-repo")
    s_missing = _trigger(committed_session_factory, settings, scope, repo_err.id)
    assert (
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-miss",
            stop_event=threading.Event(),
        ).run_once()
        is True
    )
    with committed_session_factory() as session:
        row_m = session.get(Scan, s_missing)
        assert row_m is not None
        assert row_m.failure_code == ScanFailureCode.GIT_NOT_FOUND.value

    # Create bare repo for subsequent failure/crash/timeout tests
    bare, _ = make_repo(tmp_path / "good", [{"a.py": "eval(x)\n"}], name="good.git")
    shutil.copytree(bare, override_dir / f"{repo_err.owner}__{repo_err.name}.git")

    # Engine crash (RuntimeError message must never leak into failure_reason)
    def crash_execute(self: ScanPipeline, *args: object, **kwargs: object) -> object:
        raise RuntimeError("secret internal stack detail xyz")

    s_crash = _trigger(committed_session_factory, settings, scope, repo_err.id)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", crash_execute)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-crash",
            stop_event=threading.Event(),
        ).run_once()
    with committed_session_factory() as session:
        rc = session.get(Scan, s_crash)
        assert rc is not None
        assert rc.status == ScanState.FAILED.value
        assert rc.failure_code == ScanFailureCode.ENGINE_ERROR.value
        assert rc.failure_reason == FAILURE_MESSAGES[ScanFailureCode.ENGINE_ERROR]
        assert "secret internal stack detail" not in (rc.failure_reason or "")

    # Timeout via injected monotonic clock
    mono_val = 100.0

    def fake_mono() -> float:
        return mono_val

    def slow_execute(
        self: ScanPipeline, inputs: ScanInputs, source: object, deadline: Deadline
    ) -> object:
        nonlocal mono_val
        deadline.check()
        mono_val += settings.scan_timeout_seconds + 5.0
        deadline.check()
        raise AssertionError("unreachable")

    s_to = _trigger(committed_session_factory, settings, scope, repo_err.id)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", slow_execute)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-to",
            stop_event=threading.Event(),
            monotonic_clock=fake_mono,
        ).run_once()
    with committed_session_factory() as session:
        rt = session.get(Scan, s_to)
        assert rt is not None
        assert rt.status == ScanState.FAILED.value
        assert rt.failure_code == ScanFailureCode.SCAN_TIMEOUT.value

    # Shutdown mid-scan releases back to pending without consuming an attempt
    def stop_execute(self: ScanPipeline, *args: object, **kwargs: object) -> object:
        raise ScanAborted("shutdown")

    s_shut = _trigger(committed_session_factory, settings, scope, repo_err.id)
    stop_ev = threading.Event()
    stop_ev.set()
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", stop_execute)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="w-shut",
            stop_event=stop_ev,
        ).run_once()
    with committed_session_factory() as session:
        rs = session.get(Scan, s_shut)
        assert rs is not None
        assert rs.status == ScanState.PENDING.value
        assert rs.attempts == 0

    # Crash simulation: worker A's expired lease recovered and completed by worker B (attempts = 2)
    t_base = datetime(2026, 12, 8, 14, 0, tzinfo=UTC)
    from aiscp.worker.queue import JobQueue

    q_crash = JobQueue(committed_session_factory, settings, "worker-A", clock=lambda: t_base)
    c_a = q_crash.claim()
    assert c_a is not None
    assert c_a.scan_id == s_shut

    t_expired = t_base + timedelta(seconds=settings.scan_lease_seconds + 5)
    assert (
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="worker-B",
            stop_event=threading.Event(),
            clock=lambda: t_expired,
        ).run_once()
        is True
    )
    with committed_session_factory() as session:
        rb = session.get(Scan, s_shut)
        assert rb is not None
        assert rb.status == ScanState.COMPLETED.value
        assert rb.attempts == 2

    # Lease stolen mid-execution -> results discarded with lease_lost warning
    s_stolen = _trigger(committed_session_factory, settings, scope, repo_err.id)

    def steal_during_execute(self: ScanPipeline, *args: object, **kwargs: object) -> object:
        with committed_session_factory() as s_inner:
            row_s = s_inner.get(Scan, s_stolen)
            assert row_s is not None
            row_s.lease_owner = "thief-worker"
            s_inner.commit()
        raise PipelineFailure(ScanFailureCode.GIT_FAILED)

    log_buf = io.StringIO()
    configure_logging(settings)
    monkeypatch.setattr("sys.stderr", log_buf)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", steal_during_execute)
        ScanWorker(
            settings,
            committed_session_factory,
            pipeline=ScanPipeline(settings),
            worker_id="worker-victim",
            stop_event=threading.Event(),
        ).run_once()
    assert "scan.finalize.lease_lost" in log_buf.getvalue()
    with committed_session_factory() as session:
        rv = session.get(Scan, s_stolen)
        assert rv is not None
        assert rv.status == ScanState.RUNNING.value  # not overwritten by victim
        assert rv.lease_owner == "thief-worker"
        # Clean up stolen scan so subsequent PAT canary test can use another repo

    # PAT canary isolation on failure when override is None
    with committed_session_factory() as session:
        CredentialService(session, no_ovr_settings).put(scope, "github_pat", SecretStr(CANARY_PAT))
        session.commit()
    _, repo_pat = committed_repository(name="pat-canary")
    s_pat = _trigger(committed_session_factory, no_ovr_settings, scope, repo_pat.id)

    def leak_attempt_execute(self: ScanPipeline, *args: object, **kwargs: object) -> object:
        err = GitCommandError("git_failed", detail=f"fatal: bad token {CANARY_PAT}")
        raise PipelineFailure(ScanFailureCode(err.code))

    log_buf_pat = io.StringIO()
    monkeypatch.setattr("sys.stderr", log_buf_pat)
    with monkeypatch.context() as mp:
        mp.setattr(ScanPipeline, "execute", leak_attempt_execute)
        ScanWorker(
            no_ovr_settings,
            committed_session_factory,
            pipeline=ScanPipeline(no_ovr_settings),
            worker_id="w-pat",
            stop_event=threading.Event(),
        ).run_once()
    assert CANARY_PAT not in log_buf_pat.getvalue()
    with committed_session_factory() as session:
        rp = session.get(Scan, s_pat)
        assert rp is not None
        assert CANARY_PAT not in (rp.failure_reason or "")
        CredentialService(session, no_ovr_settings).remove(scope, "github_pat")
        session.commit()
