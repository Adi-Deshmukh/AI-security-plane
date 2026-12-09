"""RemediationWorker integration tests: every deterministic outcome of one queued attempt.

Real PostgreSQL and git fixtures; the LLM is an injected fake. No repository code is executed and
no provider is contacted. The fake can raise any provider error class so the fixed reason-code
mapping, the fenced finalize and the no-leak rules are all exercised through the real pipeline.
"""

from __future__ import annotations

import io
import json
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select, text

from aiscp.ai.client import (
    CallBudget,
    LLMAuthError,
    LLMBudgetExhaustedError,
    LLMCancelledError,
    LLMClient,
    LLMError,
    LLMMalformedResponseError,
    LLMRequestError,
    LLMTransientError,
)
from aiscp.ai.types import AiProviderRuntime
from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.logging import configure_logging
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.models import Remediation
from aiscp.remediation.prompt import REMEDIATION_PROMPT_VERSION
from aiscp.repositories.models import Repository
from aiscp.settings.models import AIProviderConfig
from aiscp.settings.repository import AIProviderConfigRepository
from aiscp.settings.service import CredentialService
from aiscp.worker.remediation_runner import RemediationWorker
from tests.unit.gitsource.conftest import make_repo

CANARY = "AKIACANARYTEST000001"
FILE_PATH = "app/config.py"
DENIED_FILE = ".github/workflows/ci.yml"
LINE = 30
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def _text() -> str:
    lines = [f"value_{n:03d} = {n}" for n in range(1, 61)]
    lines[LINE - 1] = f'AWS_KEY = "{CANARY}"'
    lines[5] = "name: ci"
    return "\n".join(lines) + "\n"


def _proposal(**overrides: Any) -> str:
    payload: dict[str, Any] = {
        "file_path": FILE_PATH,
        "start_line": LINE,
        "end_line": LINE,
        "replacement": 'AWS_KEY = os.environ["AWS_ACCESS_KEY_ID"]',
        "explanation": "Read the key from the environment and rotate it.",
        "confidence": "high",
        "notes": "internal note",
    }
    payload.update(overrides)
    return json.dumps(payload)


class FakeLLM:
    """One-call fake; ``reply`` may be a string or an exception to raise."""

    provider = "fake"
    model = "fake-model"

    def __init__(self, reply: str | Exception, on_call: Callable[[], None] | None = None) -> None:
        self.reply = reply
        self.on_call = on_call
        self.calls = 0
        self.prompts: list[tuple[str, str]] = []
        self.closed = False

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.calls += 1
        self.prompts.append((system, user))
        if self.on_call is not None:
            self.on_call()
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _clean_remediation_audit(committed_session_factory: SessionFactory) -> Iterator[None]:
    """Remove committed remediation audit events so the next session's downgrade stays valid.

    These actions are added by a later migration; leaving them in ``aiscp_test`` would make the
    older CHECK constraint from that migration's downgrade step reject existing rows.
    """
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
def worker_settings(valid_env: dict[str, str], test_database_url: str, tmp_path: Path) -> Settings:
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
    """Configure an AI provider for the seeded org; remove it afterwards."""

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
                scope, "ai_api_key", SecretStr("sk-worker-canary-key")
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
    committed_repository: Callable[..., tuple[Scope, Repository]],
    tmp_path: Path,
) -> tuple[Scope, Repository, str]:
    scope, repo = committed_repository(name="rem-worker-seed")
    bare, shas = make_repo(
        tmp_path,
        [{FILE_PATH: _text(), DENIED_FILE: _text()}],
        name="rem_worker_seed_tmp.git",
    )
    bare.rename(tmp_path / "fixtures" / f"{repo.owner}__{repo.name}.git")
    return scope, repo, shas[0]


def _seed_attempt(
    factory: SessionFactory,
    scope: Scope,
    repo: Repository,
    commit_sha: str,
    *,
    file_path: str = FILE_PATH,
    line: int = LINE,
    scanner: str = "aiscp-pattern-rules",
    rule_id: str = "SEC-AWS-KEY",
) -> tuple[uuid.UUID, uuid.UUID]:
    finding_id, remediation_id = uuid.uuid7(), uuid.uuid7()
    with factory() as session:
        session.add(
            Finding(
                id=finding_id,
                organization_id=repo.organization_id,
                repository_id=repo.id,
                fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
                rule_id=rule_id,
                rule_name="Hardcoded AWS access key ID",
                category="secrets",
                cwe="CWE-798",
                severity="critical",
                scanner=scanner,
                file_path=file_path,
                line=line,
                end_line=line,
                description="Pattern may indicate a hardcoded AWS access key ID.",
                evidence="AWS_KEY = [REDACTED]",
                remediation="Move AWS credentials to environment variables.",
                commit_sha=commit_sha,
                first_seen_at=NOW,
                last_seen_at=NOW,
                status="open",
                status_changed_at=NOW,
            )
        )
        session.flush()
        session.add(
            Remediation(
                id=remediation_id,
                organization_id=repo.organization_id,
                repository_id=repo.id,
                finding_id=finding_id,
                attempt_number=1,
                status=RemediationState.QUEUED.value,
                commit_sha=commit_sha,
                file_path=file_path,
                max_attempts=2,
                requested_by=scope.user_id,
            )
        )
        session.commit()
    return finding_id, remediation_id


def _make_worker(
    settings: Settings,
    factory: SessionFactory,
    reply: str | Exception | Callable[[], str | Exception],
    *,
    stop_event: threading.Event | None = None,
    client_factory_error: Exception | None = None,
    on_call: Callable[[], None] | None = None,
) -> tuple[RemediationWorker, FakeLLM]:
    fake = FakeLLM(reply if not callable(reply) else reply(), on_call=on_call)

    def llm_factory(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        if client_factory_error is not None:
            raise client_factory_error
        return fake

    worker = RemediationWorker(
        settings,
        factory,
        worker_id="w-rem-test",
        stop_event=stop_event or threading.Event(),
        llm_client_factory=llm_factory,
    )
    return worker, fake


def _row(factory: SessionFactory, remediation_id: uuid.UUID) -> Remediation:
    with factory() as session:
        row = session.get(Remediation, remediation_id)
        assert row is not None
        session.expunge(row)
        return row


def _audit(
    factory: SessionFactory, action: AuditAction, remediation_id: uuid.UUID
) -> list[AuditEvent]:
    with factory() as session:
        return list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.action == action.value,
                    AuditEvent.target_id == str(remediation_id),
                )
            )
        )


def test_worker_proposes_with_full_provenance_and_honest_checks(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, _proposal())

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.PROPOSED.value
    assert row.reason_code is None
    assert row.blob_sha is not None
    assert len(row.blob_sha) == 40
    assert row.provider == "openai"
    assert row.model == "gpt-test"
    assert row.prompt_version == REMEDIATION_PROMPT_VERSION
    assert (row.window_start_line, row.window_end_line) == (LINE - 5, LINE + 5)
    assert (row.edit_start_line, row.edit_end_line) == (LINE, LINE)
    assert row.diff is not None
    assert row.diff.startswith(f"--- a/{FILE_PATH}\n")
    assert row.diff_sha256 is not None
    assert len(row.diff_sha256) == 64
    assert row.model_confidence == "high"
    assert row.model_notes == "internal note"
    assert "rotate" in (row.explanation or "")
    assert row.checks is not None
    assert row.checks["static_only"] is True
    assert {check["name"]: check["result"] for check in row.checks["checks"]} == {
        "patch_guards": "passed",
        "originating_rule": "passed",
        "new_findings": "passed",
    }
    assert fake.calls == 1
    assert fake.closed is True
    system, user = fake.prompts[0]
    assert CANARY not in system + user
    events = _audit(committed_session_factory, AuditAction.REMEDIATION_PROPOSED, rid)
    assert len(events) == 1
    metadata = events[0].metadata_ or {}
    assert metadata["remediation_id"] == str(rid)
    assert "diff" not in metadata
    assert "explanation" not in metadata


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("not json", "schema_invalid"),
        (_proposal(replacement="[REDACTED]"), "redaction_placeholder"),
        (_proposal(start_line=LINE - 5, end_line=LINE - 5), "range_outside_window"),
        (_proposal(file_path="app/other.py"), "path_mismatch"),
    ],
    ids=["schema", "placeholder", "range", "path"],
)
def test_guards_reject_without_storing_a_patch(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    reply: str,
    code: str,
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, reply)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.REJECTED.value
    assert row.reason_code == code
    assert row.diff is None
    assert row.diff_sha256 is None
    assert row.explanation is None
    assert fake.closed is True
    events = _audit(committed_session_factory, AuditAction.REMEDIATION_REJECTED, rid)
    assert len(events) == 1
    assert (events[0].metadata_ or {})["reason_code"] == code


def test_denied_path_is_rejected_without_any_llm_call(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(
        committed_session_factory, scope, repo, sha, file_path=DENIED_FILE, line=6
    )
    worker, fake = _make_worker(worker_settings, committed_session_factory, _proposal())

    assert worker.run_once() is True
    assert fake.calls == 0
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.REJECTED.value
    assert row.reason_code == "path_denied"
    assert row.provider is None
    assert row.prompt_version is None


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (LLMTransientError(), "failed", "provider_timeout"),
        (LLMBudgetExhaustedError(), "failed", "provider_timeout"),
        (LLMAuthError(), "failed", "provider_error"),
        (LLMRequestError(), "failed", "provider_error"),
        (LLMMalformedResponseError(), "rejected", "schema_invalid"),
    ],
    ids=["transient", "budget", "auth", "request", "malformed"],
)
def test_provider_errors_map_to_fixed_codes(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    error: LLMError,
    status: str,
    code: str,
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, error)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == status
    assert row.reason_code == code
    assert row.diff is None
    assert row.explanation is None
    assert fake.calls == 1
    assert fake.closed is True


def test_client_construction_error_is_provider_error(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(
        worker_settings,
        committed_session_factory,
        _proposal(),
        client_factory_error=LLMRequestError(),
    )

    assert worker.run_once() is True
    assert fake.calls == 0
    row = _row(committed_session_factory, rid)
    assert row.status == "failed"
    assert row.reason_code == "provider_error"


def test_stop_during_call_releases_attempt_to_queue(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    stop_event = threading.Event()
    worker, fake = _make_worker(
        worker_settings,
        committed_session_factory,
        LLMCancelledError(),
        stop_event=stop_event,
        on_call=stop_event.set,
    )

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.QUEUED.value
    assert row.reason_code is None
    assert row.attempts == 0
    assert fake.calls == 1
    assert fake.closed is True


def test_missing_ai_config_fails_without_calling_the_model(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
) -> None:
    scope, repo, sha = seeded_repo
    with committed_session_factory() as session:
        assert AIProviderConfigRepository(session).get(repo.organization_id) is None
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, _proposal())

    assert worker.run_once() is True
    assert fake.calls == 0
    row = _row(committed_session_factory, rid)
    assert row.status == "failed"
    assert row.reason_code == "ai_not_configured"


def test_unreadable_source_fails_without_calling_the_model(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    ai_config: Callable[[Scope], None],
    tmp_path: Path,
) -> None:
    scope, repo = committed_repository(name="rem-worker-no-source")
    ai_config(scope)
    sha = "a" * 40
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, _proposal())

    assert worker.run_once() is True
    assert fake.calls == 0
    row = _row(committed_session_factory, rid)
    assert row.status == "failed"
    assert row.reason_code == "source_unavailable"


def test_unexpected_exception_fails_internally_without_leaking_text(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    canary_message = "unexpected-message-" + "z" * 24
    worker, _ = _make_worker(
        worker_settings, committed_session_factory, RuntimeError(canary_message)
    )
    log_buf = io.StringIO()
    configure_logging(worker_settings)
    monkeypatch.setattr("sys.stderr", log_buf)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == "failed"
    assert row.reason_code == "internal_error"
    assert row.explanation is None
    assert row.diff is None
    assert canary_message not in log_buf.getvalue()
    assert "RuntimeError" in log_buf.getvalue()


def test_lost_lease_skips_terminal_write(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    worker, fake = _make_worker(worker_settings, committed_session_factory, _proposal())
    monkeypatch.setattr(worker._queue, "is_owned", lambda _session, _claimed: None)
    log_buf = io.StringIO()
    configure_logging(worker_settings)
    monkeypatch.setattr("sys.stderr", log_buf)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.RUNNING.value
    assert row.reason_code is None
    assert row.diff is None
    assert "remediation.worker.finalize.lease_lost" in log_buf.getvalue()
    assert fake.calls == 1


def test_proposal_that_keeps_the_rule_is_proposed_with_failed_check(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    reply = _proposal(replacement=f'AWS_KEY_2 = "{CANARY}"')
    worker, _ = _make_worker(worker_settings, committed_session_factory, reply)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.PROPOSED.value
    assert row.checks is not None
    checks = {check["name"]: check["result"] for check in row.checks["checks"]}
    assert checks["patch_guards"] == "passed"
    assert checks["originating_rule"] == "failed"


def test_explanation_secret_is_redacted_before_storage(
    worker_settings: Settings,
    committed_session_factory: SessionFactory,
    seeded_repo: tuple[Scope, Repository, str],
    ai_config: Callable[[Scope], None],
) -> None:
    scope, repo, sha = seeded_repo
    ai_config(scope)
    _, rid = _seed_attempt(committed_session_factory, scope, repo, sha)
    reply = _proposal(
        explanation=f"The hardcoded key {CANARY} should be read from the environment."
    )
    worker, _ = _make_worker(worker_settings, committed_session_factory, reply)

    assert worker.run_once() is True
    row = _row(committed_session_factory, rid)
    assert row.status == RemediationState.PROPOSED.value
    assert CANARY not in (row.explanation or "")
    assert "[REDACTED]" in (row.explanation or "")
