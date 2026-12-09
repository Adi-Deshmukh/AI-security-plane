"""Auto-remediation (quick 261209-aut): a completed scan queues fix proposals itself.

When AI is configured and a scan finishes, findings that are new or reopened in that scan get a
queued remediation attempt (capped per scan); the remediation worker then proposes as usual. No
operator request is involved. Skips are silent and bounded: no AI, nothing new, denied paths,
an active attempt, an operator-reviewed current attempt, or the per-finding cap.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select, text

from aiscp.ai.client import CallBudget, LLMAuthError, LLMClient
from aiscp.ai.types import AiProviderRuntime
from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.remediation.service import RemediationService
from aiscp.repositories.models import Repository
from aiscp.scans.models import ScanMode
from aiscp.scans.service import ScanService
from aiscp.settings.models import AIProviderConfig
from aiscp.settings.repository import AIProviderConfigRepository
from aiscp.settings.service import CredentialService
from aiscp.worker.pipeline import ScanPipeline
from aiscp.worker.remediation_runner import RemediationWorker
from aiscp.worker.runner import ScanWorker
from tests.unit.gitsource.conftest import make_repo

CANARY = "AKIACANARYTEST000001"
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clean_remediation_audit(committed_session_factory: SessionFactory) -> Iterator[None]:
    yield
    with committed_session_factory() as session:
        session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_append_only"))
        try:
            session.execute(delete(AuditEvent).where(AuditEvent.action.like("remediation.%")))
        finally:
            session.execute(
                text("ALTER TABLE audit_events ENABLE TRIGGER audit_events_append_only")
            )
        session.commit()


@pytest.fixture
def auto_settings(valid_env: dict[str, str], test_database_url: str, tmp_path: Path) -> Settings:
    (tmp_path / "workdirs").mkdir()
    (tmp_path / "fixtures").mkdir()
    return load_settings(
        database_url=test_database_url,
        scan_workdir_root=tmp_path / "workdirs",
        scan_clone_source_override_dir=tmp_path / "fixtures",
        remediation_context_lines=5,
        remediation_lease_seconds=120,
    )


@pytest.fixture
def ai_config(
    committed_session_factory: SessionFactory, default_org_id: uuid.UUID
) -> Iterator[Callable[[Scope], None]]:
    def _configure(scope: Scope) -> None:
        with committed_session_factory() as session:
            if AIProviderConfigRepository(session).get(default_org_id) is None:
                session.add(
                    AIProviderConfig(
                        id=uuid.uuid7(),
                        organization_id=default_org_id,
                        provider="openai",
                        model="gpt-test",
                        base_url=None,
                    )
                )
            CredentialService(session, load_settings()).put(
                scope, "ai_api_key", SecretStr("sk-auto-canary-key")
            )
            session.commit()

    yield _configure

    with committed_session_factory() as session:
        config = AIProviderConfigRepository(session).get(default_org_id)
        if config is not None:
            session.delete(config)
        CredentialService(session, load_settings()).remove(
            Scope(organization_id=default_org_id, user_id=uuid.UUID(int=0)), "ai_api_key"
        )
        session.commit()


@pytest.fixture
def seeded_repo(
    committed_repository: Callable[..., tuple[Scope, Repository]], tmp_path: Path
) -> tuple[Scope, Repository, str]:
    scope, repo = committed_repository(name="auto-rem-seed")
    bare, shas = make_repo(
        tmp_path,
        [{"secret.py": f'AWS_KEY = "{CANARY}"\n'}],
        name="auto_rem_seed_tmp.git",
    )
    bare.rename(tmp_path / "fixtures" / f"{repo.owner}__{repo.name}.git")
    return scope, repo, shas[0]


class FakeLLM:
    provider = "fake"
    model = "fake-model"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = 0

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.calls += 1
        return self.reply

    def close(self) -> None:
        return None


class _AuthFailingLLM:
    """Scan AI-stage fake: a 401 keeps the scan regex-only without any network call."""

    provider = "fake"
    model = "fake-model"

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        raise LLMAuthError(status_code=401)

    def close(self) -> None:
        return None


def _scan_worker(settings: Settings, factory: SessionFactory) -> ScanWorker:
    def llm_factory(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        return _AuthFailingLLM()

    return ScanWorker(
        settings,
        factory,
        pipeline=ScanPipeline(settings, llm_client_factory=llm_factory),
        worker_id="w-auto-scan",
        stop_event=threading.Event(),
    )


def _trigger(factory: SessionFactory, settings: Settings, scope: Scope, repo_id: uuid.UUID) -> None:
    with factory() as session:
        ScanService(session, settings).trigger(scope, repo_id, mode=ScanMode.FULL)
        session.commit()


def _remediations(factory: SessionFactory, repo_id: uuid.UUID) -> list[Remediation]:
    with factory() as session:
        rows = list(
            session.scalars(select(Remediation).where(Remediation.repository_id == repo_id))
        )
        for row in rows:
            session.expunge(row)
        return rows


def test_scan_completion_auto_queues_then_worker_proposes(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True

    rows = _remediations(committed_session_factory, repo.id)
    assert len(rows) >= 1
    assert all(row.status == RemediationState.QUEUED.value for row in rows)
    assert all(row.requested_by is None for row in rows)
    queued = rows[0]

    with committed_session_factory() as session:
        events = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.action == AuditAction.REMEDIATION_REQUESTED.value,
                    AuditEvent.target_id == str(queued.id),
                )
            )
        )
    assert len(events) == 1
    assert events[0].actor_user_id is None
    assert (events[0].metadata_ or {}).get("trigger") == "scan_auto"

    reply = json.dumps(
        {
            "file_path": "secret.py",
            "start_line": 1,
            "end_line": 1,
            "replacement": 'AWS_KEY = os.environ["AWS_ACCESS_KEY_ID"]',
            "explanation": "Read the key from the environment.",
        }
    )
    fake = FakeLLM(reply)

    def factory(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        return fake

    worker = RemediationWorker(
        auto_settings,
        committed_session_factory,
        worker_id="w-auto-rem",
        stop_event=threading.Event(),
        llm_client_factory=factory,
    )
    assert worker.run_once() is True

    rows = _remediations(committed_session_factory, repo.id)
    assert sum(row.status == RemediationState.PROPOSED.value for row in rows) == 1
    assert fake.calls == 1


def test_no_ai_configured_scan_queues_nothing(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    default_org_id: uuid.UUID,
) -> None:
    scope, repo, _sha = seeded_repo
    with committed_session_factory() as session:
        row = AIProviderConfigRepository(session).get(default_org_id)
        if row is not None:
            session.delete(row)
            session.commit()
    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True
    assert _remediations(committed_session_factory, repo.id) == []


def test_rescan_without_new_findings_queues_nothing_more(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True
    first_count = len(_remediations(committed_session_factory, repo.id))
    assert first_count >= 1

    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True
    assert len(_remediations(committed_session_factory, repo.id)) == first_count


def _seed_finding(
    factory: SessionFactory,
    repo: Repository,
    *,
    severity: str = "high",
    file_path: str = "src/app.py",
    line: int = 1,
    status: str = "open",
) -> uuid.UUID:
    finding_id = uuid.uuid7()
    with factory() as session:
        session.add(
            Finding(
                id=finding_id,
                organization_id=repo.organization_id,
                repository_id=repo.id,
                fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
                rule_id="SEC-AWS-KEY",
                rule_name="Hardcoded AWS access key ID",
                category="secrets",
                cwe="CWE-798",
                severity=severity,
                scanner="aiscp-pattern-rules",
                file_path=file_path,
                line=line,
                end_line=line,
                description="Pattern may indicate a hardcoded AWS access key ID.",
                evidence="AWS_KEY = [REDACTED]",
                remediation="Move to environment variables.",
                commit_sha="a" * 40,
                first_seen_at=NOW,
                last_seen_at=NOW,
                status=status,
                status_changed_at=NOW,
            )
        )
        session.commit()
    return finding_id


def _seed_attempt(
    factory: SessionFactory,
    repo: Repository,
    finding_id: uuid.UUID,
    attempt_number: int,
    status: str,
) -> uuid.UUID:
    rid = uuid.uuid7()
    with factory() as session:
        row = Remediation(
            id=rid,
            organization_id=repo.organization_id,
            repository_id=repo.id,
            finding_id=finding_id,
            attempt_number=attempt_number,
            status=status,
            commit_sha="a" * 40,
            file_path="src/app.py",
            max_attempts=2,
        )
        if status not in ("queued", "running"):
            row.finished_at = NOW
        if status in ("proposed", "accepted"):
            row.diff = "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-a\n+b\n"
            row.diff_sha256 = "d" * 64
            row.checks = {
                "schema_version": 1,
                "static_only": True,
                "notice": "No sandbox or runtime validation was performed.",
                "threshold_severity": "low",
                "checks": [{"name": "patch_guards", "result": "passed"}],
            }
        if status == "rejected":
            row.reason_code = "no_op"
        if status == "accepted":
            row.decided_at = NOW
        session.add(row)
        session.commit()
    return rid


def test_queue_auto_for_findings_respects_cap_and_order(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    severities = ["info", "low", "medium", "high", "critical"]
    ids = [
        _seed_finding(committed_session_factory, repo, severity=severities[i % 5], line=i + 1)
        for i in range(30)
    ]
    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, ids, scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 25
    rows = _remediations(committed_session_factory, repo.id)
    assert len(rows) == 25
    by_id = {row.finding_id: row for row in rows}
    with committed_session_factory() as session:
        queued_severities: set[str] = set()
        for fid in by_id:
            finding_row = session.get(Finding, fid)
            assert finding_row is not None
            queued_severities.add(finding_row.severity)
    assert "critical" in queued_severities


@pytest.mark.parametrize("status", ["proposed", "accepted", "queued"])
def test_queue_auto_skips_reviewed_or_active_current_attempt(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    status: str,
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    finding_id = _seed_finding(committed_session_factory, repo)
    _seed_attempt(committed_session_factory, repo, finding_id, 1, status)
    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, [finding_id], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 0
    assert len(_remediations(committed_session_factory, repo.id)) == 1


def _seed_pr(
    factory: SessionFactory, repo: Repository, remediation_id: uuid.UUID, status: str
) -> None:
    with factory() as session:
        session.add(
            RemediationPullRequest(
                id=uuid.uuid7(),
                organization_id=repo.organization_id,
                repository_id=repo.id,
                remediation_id=remediation_id,
                status=status,
                branch_name="aiscp/fix-x-a1",
                base_branch="main",
                base_sha="b" * 40,
                head_sha="c" * 40,
                pr_number=7,
                pr_url="https://github.com/o/r/pull/7",
                merge_commit_sha="e" * 40 if status == "merged" else None,
                merged_at=NOW if status == "merged" else None,
            )
        )
        session.commit()


@pytest.mark.parametrize(
    ("pr_status", "expected_queued"), [("merged", 1), ("closed", 1), ("open", 0)]
)
def test_queue_auto_retries_reopened_finding_whose_pr_is_finished(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    pr_status: str,
    expected_queued: int,
) -> None:
    """Quick 261210-3ng: a merged/closed PR no longer pins a reopened finding to it."""
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    finding_id = _seed_finding(committed_session_factory, repo, status="reopened")
    rid = _seed_attempt(committed_session_factory, repo, finding_id, 1, "accepted")
    _seed_pr(committed_session_factory, repo, rid, pr_status)
    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, [finding_id], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == expected_queued
    rows = _remediations(committed_session_factory, repo.id)
    assert len(rows) == 1 + expected_queued
    if expected_queued:
        assert max(r.attempt_number for r in rows) == 2


def test_queue_auto_backlog_does_not_repropose_after_operator_closed_pr(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    """A still-open finding whose PR the operator closed is not in this scan's transitions."""
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    finding_id = _seed_finding(committed_session_factory, repo)
    rid = _seed_attempt(committed_session_factory, repo, finding_id, 1, "accepted")
    _seed_pr(committed_session_factory, repo, rid, "closed")
    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, [], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 0


def test_queue_auto_skips_denied_paths_and_attempt_cap(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    denied = _seed_finding(committed_session_factory, repo, file_path=".github/workflows/ci.yml")
    capped = _seed_finding(committed_session_factory, repo, file_path="src/capped.py")
    for number in range(1, 6):
        _seed_attempt(committed_session_factory, repo, capped, number, "rejected")

    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, [denied, capped], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 0
    rows = _remediations(committed_session_factory, repo.id)
    assert {row.finding_id for row in rows} == {capped}


# -- quick 261209-x2e: backlog of open findings that never had an attempt ---------------------


def test_rescan_queues_open_findings_that_never_had_an_attempt(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    default_org_id: uuid.UUID,
) -> None:
    """Regression (dev DB): findings first seen before auto-queue existed were never proposed.

    The first scan runs with no AI configured, so its new findings get no attempt. Once AI is
    configured, the next scan has nothing new but must still queue those stranded findings.
    """
    scope, repo, _sha = seeded_repo
    with committed_session_factory() as session:
        row = AIProviderConfigRepository(session).get(default_org_id)
        if row is not None:
            session.delete(row)
            session.commit()
    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True
    assert _remediations(committed_session_factory, repo.id) == []

    ai_config(scope)
    _trigger(committed_session_factory, auto_settings, scope, repo.id)
    assert _scan_worker(auto_settings, committed_session_factory).run_once() is True
    rows = _remediations(committed_session_factory, repo.id)
    assert len(rows) >= 1
    assert all(row.status == RemediationState.QUEUED.value for row in rows)


def test_backlog_only_takes_open_findings_with_no_attempt_in_this_repo(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    committed_repository: Callable[..., tuple[Scope, Repository]],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    untouched = _seed_finding(committed_session_factory, repo, file_path="src/a.py")
    tried = _seed_finding(committed_session_factory, repo, file_path="src/b.py")
    _seed_attempt(committed_session_factory, repo, tried, 1, "rejected")
    _seed_finding(committed_session_factory, repo, file_path="src/c.py", status="fixed")
    _other_scope, other_repo = committed_repository(name="auto-rem-other")
    _seed_finding(committed_session_factory, other_repo, file_path="src/d.py")

    with committed_session_factory() as session:
        queued = RemediationService(session, auto_settings).queue_auto_for_findings(
            repo.organization_id, [], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 1
    queued_rows = [
        row
        for row in _remediations(committed_session_factory, repo.id)
        if row.status == RemediationState.QUEUED.value
    ]
    assert [row.finding_id for row in queued_rows] == [untouched]
    assert _remediations(committed_session_factory, other_repo.id) == []


def test_new_findings_take_the_cap_before_the_backlog(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, _sha = seeded_repo
    ai_config(scope)
    settings = auto_settings.model_copy(update={"remediation_auto_max_per_scan": 2})
    new_low = _seed_finding(committed_session_factory, repo, severity="low", line=1)
    backlog = [
        _seed_finding(committed_session_factory, repo, severity="critical", line=10 + i)
        for i in range(3)
    ]
    with committed_session_factory() as session:
        queued = RemediationService(session, settings).queue_auto_for_findings(
            repo.organization_id, [new_low], scan_id=uuid.uuid7(), repository_id=repo.id
        )
        session.commit()
    assert queued == 2
    queued_ids = {row.finding_id for row in _remediations(committed_session_factory, repo.id)}
    assert new_low in queued_ids
    assert len(queued_ids & set(backlog)) == 1


# -- quick 261210-0z1: the idle worker loop runs the auto-publish sweep -----------------------


def test_idle_worker_loop_runs_the_auto_publish_sweep_throttled(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import aiscp.worker.remediation_runner as runner_mod

    calls: list[int] = []
    stop = threading.Event()
    ticks = iter([0.0, 1.0, 100.0])

    def fake_sweep(**kwargs: object) -> None:
        calls.append(1)
        if len(calls) == 2:
            stop.set()

    def mono() -> float:
        try:
            return next(ticks)
        except StopIteration:
            stop.set()
            return 1000.0

    monkeypatch.setattr(runner_mod, "sweep_auto_publish", fake_sweep)
    worker = RemediationWorker(
        auto_settings.model_copy(
            update={"remediation_auto_publish_sweep_seconds": 60, "worker_poll_interval_seconds": 0}
        ),
        committed_session_factory,
        worker_id="w-sweep",
        stop_event=stop,
        monotonic_clock=mono,
    )
    monkeypatch.setattr(worker, "run_once", lambda: False)
    worker.run_forever()
    # t=0 sweeps, t=1 is inside the 60 s window, t=100 sweeps again.
    assert len(calls) == 2


def test_sweep_errors_never_stop_the_worker(
    auto_settings: Settings,
    committed_session_factory: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import aiscp.worker.remediation_runner as runner_mod

    def boom(**kwargs: object) -> None:
        raise RuntimeError("github down")

    monkeypatch.setattr(runner_mod, "sweep_auto_publish", boom)
    worker = RemediationWorker(
        auto_settings,
        committed_session_factory,
        worker_id="w-sweep-err",
        stop_event=threading.Event(),
    )
    worker.sweep_once()  # logged, not raised
