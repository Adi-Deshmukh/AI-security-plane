"""Push trigger end to end (quick 261210-1uq).

* The first completed FULL scan installs the GitHub Actions workflow (fake GitHub); an
  INCREMENTAL scan never does; an install failure never changes the scan outcome.
* End to end: install -> ``POST /api/v1/ci/push`` with the token GitHub received -> the scan
  worker runs an incremental scan of the pushed fixture commit -> a fix proposal is queued for
  the finding introduced by that push.
"""

from __future__ import annotations

import shutil
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from aiscp.ai.client import CallBudget, LLMAuthError, LLMClient
from aiscp.ai.types import AiProviderRuntime
from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.ci.workflow import SECRET_NAME, WORKFLOW_PATH
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.main import create_app
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.models import Remediation
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanMode, ScanState
from aiscp.scans.service import ScanService
from aiscp.settings.models import AIProviderConfig
from aiscp.settings.repository import AIProviderConfigRepository
from aiscp.settings.service import CredentialService
from aiscp.worker.pipeline import ScanPipeline
from aiscp.worker.runner import ScanWorker
from tests.ci_fakes import FakeCiGitHub
from tests.unit.gitsource.conftest import make_repo

PUBLIC_URL = "https://scan-hooks.example.com"
PAT = "ghp_cipushtriggertesttoken0123456789abcd"
CANARY = "AKIACANARYPUSH000001"
CLEAN: dict[str, str | bytes | None] = {"app.py": "def add(a, b):\n    return a + b\n"}
PUSHED: dict[str, str | bytes | None] = {"secret.py": f'AWS_KEY = "{CANARY}"\n'}


class _AuthFailingLLM:
    """Scan AI-stage fake: a 401 keeps the scan regex-only without any network call."""

    provider = "fake"
    model = "fake-model"

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        raise LLMAuthError(status_code=401)

    def close(self) -> None:
        return None


def _settings(tmp_path: Path, test_database_url: str, *, public_url: str | None) -> Settings:
    (tmp_path / "workdirs").mkdir(exist_ok=True)
    (tmp_path / "fixtures").mkdir(exist_ok=True)
    return load_settings(
        database_url=test_database_url,
        scan_workdir_root=tmp_path / "workdirs",
        scan_clone_source_override_dir=tmp_path / "fixtures",
        public_base_url=public_url,
    )


@pytest.fixture
def ci_settings(valid_env: dict[str, str], test_database_url: str, tmp_path: Path) -> Settings:
    return _settings(tmp_path, test_database_url, public_url=PUBLIC_URL)


@pytest.fixture
def credentials(
    committed_session_factory: SessionFactory, default_org_id: uuid.UUID, ci_settings: Settings
) -> Iterator[Callable[..., None]]:
    """Store the GitHub PAT (and optionally an AI provider) for a scope with a real user."""
    stored_ai = False

    def _put(scope: Scope, *, ai: bool = False) -> None:
        nonlocal stored_ai
        with committed_session_factory() as session:
            creds = CredentialService(session, ci_settings)
            creds.put(scope, "github_pat", SecretStr(PAT))
            if ai:
                stored_ai = True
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
                creds.put(scope, "ai_api_key", SecretStr("sk-ci-key"))
            session.commit()

    yield _put

    sentinel = Scope(organization_id=default_org_id, user_id=uuid.UUID(int=0))
    with committed_session_factory() as session:
        creds = CredentialService(session, ci_settings)
        creds.remove(sentinel, "github_pat")
        if stored_ai:
            config = AIProviderConfigRepository(session).get(default_org_id)
            if config is not None:
                session.delete(config)
            creds.remove(sentinel, "ai_api_key")
        session.commit()


def _worker(settings: Settings, factory: SessionFactory, github: FakeCiGitHub) -> ScanWorker:
    def llm_factory(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        return _AuthFailingLLM()

    return ScanWorker(
        settings,
        factory,
        pipeline=ScanPipeline(settings, llm_client_factory=llm_factory),
        worker_id="w-ci-push",
        stop_event=threading.Event(),
        ci_client_factory=github.client,
    )


def _chmod_and_retry(func: Callable[[str], object], path: str, _exc: BaseException) -> None:
    Path(path).chmod(0o700)  # git marks pack files read-only on Windows
    func(path)


def _fixture_repo(
    tmp_path: Path, repo: Repository, commits: list[dict[str, str | bytes | None]], tag: str
) -> list[str]:
    bare, shas = make_repo(tmp_path / tag, commits, name="origin.git")
    target = tmp_path / "fixtures" / f"{repo.owner}__{repo.name}.git"
    if target.exists():
        shutil.rmtree(target, onexc=_chmod_and_retry)
    shutil.copytree(bare, target)
    return shas


def _trigger(
    factory: SessionFactory,
    settings: Settings,
    scope: Scope,
    repo_id: uuid.UUID,
    mode: ScanMode = ScanMode.FULL,
) -> uuid.UUID:
    with factory() as session:
        result = ScanService(session, settings).trigger(scope, repo_id, mode=mode)
        session.commit()
        return result.scan.id


def _scan(factory: SessionFactory, scan_id: uuid.UUID) -> Scan:
    with factory() as session:
        row = session.get(Scan, scan_id)
        assert row is not None
        session.expunge(row)
        return row


def _repo_row(factory: SessionFactory, repo_id: uuid.UUID) -> Repository:
    with factory() as session:
        row = session.get(Repository, repo_id)
        assert row is not None
        session.expunge(row)
        return row


def test_first_full_scan_installs_push_trigger(
    tmp_path: Path,
    ci_settings: Settings,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    credentials: Callable[..., None],
) -> None:
    scope, repo = committed_repository(name="ci-first-full")
    credentials(scope)
    github = FakeCiGitHub(owner=repo.owner, name=repo.name)
    _fixture_repo(tmp_path, repo, [CLEAN], "v1")
    scan_id = _trigger(committed_session_factory, ci_settings, scope, repo.id)

    assert _worker(ci_settings, committed_session_factory, github).run_once() is True

    assert _scan(committed_session_factory, scan_id).status == ScanState.COMPLETED.value
    row = _repo_row(committed_session_factory, repo.id)
    assert row.ci_status == "installed"
    assert row.ci_installed_at is not None
    assert (repo.default_branch, WORKFLOW_PATH) in github.files
    assert SECRET_NAME in github.secrets
    with committed_session_factory() as session:
        event = session.scalars(
            select(AuditEvent).where(
                AuditEvent.action == AuditAction.REPOSITORY_CI_INSTALLED.value,
                AuditEvent.target_id == str(repo.id),
            )
        ).one()
    assert event.actor_user_id is None
    assert event.metadata_["automatic"] is True


def test_incremental_scan_never_installs(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    ci_settings: Settings,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    credentials: Callable[..., None],
) -> None:
    scope, repo = committed_repository(name="ci-incremental-only")
    credentials(scope)
    github = FakeCiGitHub(owner=repo.owner, name=repo.name)
    no_url = _settings(tmp_path, test_database_url, public_url=None)
    _fixture_repo(tmp_path, repo, [CLEAN], "v1")
    _trigger(committed_session_factory, no_url, scope, repo.id)
    assert _worker(no_url, committed_session_factory, github).run_once() is True
    assert github.calls == []  # no public URL: auto-install skipped

    _fixture_repo(tmp_path, repo, [CLEAN, PUSHED], "v2")
    scan_id = _trigger(committed_session_factory, ci_settings, scope, repo.id, ScanMode.INCREMENTAL)
    assert _worker(ci_settings, committed_session_factory, github).run_once() is True

    scan = _scan(committed_session_factory, scan_id)
    assert scan.status == ScanState.COMPLETED.value
    assert scan.mode == ScanMode.INCREMENTAL.value
    assert github.calls == []
    assert _repo_row(committed_session_factory, repo.id).ci_status == "not_installed"


def test_install_failure_leaves_scan_completed(
    tmp_path: Path,
    ci_settings: Settings,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    credentials: Callable[..., None],
) -> None:
    scope, repo = committed_repository(name="ci-install-fails")
    credentials(scope)
    github = FakeCiGitHub(owner=repo.owner, name=repo.name, fail={"public_key": 503})
    _fixture_repo(tmp_path, repo, [CLEAN], "v1")
    scan_id = _trigger(committed_session_factory, ci_settings, scope, repo.id)

    assert _worker(ci_settings, committed_session_factory, github).run_once() is True

    scan = _scan(committed_session_factory, scan_id)
    assert scan.status == ScanState.COMPLETED.value
    assert scan.failure_code is None
    row = _repo_row(committed_session_factory, repo.id)
    assert row.ci_status == "failed"
    assert row.ci_error == "github_unavailable"
    assert row.last_scan_status == "completed"


def test_push_end_to_end_incremental_scan_queues_fix(
    tmp_path: Path,
    ci_settings: Settings,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    credentials: Callable[..., None],
) -> None:
    scope, repo = committed_repository(name="ci-push-e2e")
    credentials(scope, ai=True)
    github = FakeCiGitHub(owner=repo.owner, name=repo.name)
    worker = _worker(ci_settings, committed_session_factory, github)

    # 1. First full scan of a clean commit installs the trigger.
    _fixture_repo(tmp_path, repo, [CLEAN], "v1")
    _trigger(committed_session_factory, ci_settings, scope, repo.id)
    assert worker.run_once() is True
    assert _repo_row(committed_session_factory, repo.id).ci_status == "installed"
    trigger_token = github.decrypt_secret(SECRET_NAME)

    # 2. A push lands a new commit that introduces a hard-coded key.
    shas = _fixture_repo(tmp_path, repo, [CLEAN, PUSHED], "v2")
    client = TestClient(create_app(ci_settings), base_url="http://localhost")
    response = client.post(
        "/api/v1/ci/push",
        json={"before": shas[0], "after": shas[1], "ref": "refs/heads/main"},
        headers={"Authorization": f"Bearer {trigger_token}"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "queued"
    scan_id = uuid.UUID(response.json()["scan_id"])

    # 3. The worker runs it as an incremental scan of exactly the pushed diff.
    assert worker.run_once() is True
    scan = _scan(committed_session_factory, scan_id)
    assert scan.status == ScanState.COMPLETED.value
    assert scan.mode == ScanMode.INCREMENTAL.value
    assert scan.before_sha == shas[0]
    assert scan.commit_sha == shas[1]
    assert scan.triggered_by is None
    assert (scan.new_count or 0) >= 1

    # 4. A fix proposal is queued for the finding the push introduced.
    with committed_session_factory() as session:
        findings = list(
            session.scalars(
                select(Finding).where(
                    Finding.repository_id == repo.id, Finding.file_path == "secret.py"
                )
            )
        )
        assert findings
        queued = list(
            session.scalars(
                select(Remediation).where(
                    Remediation.repository_id == repo.id,
                    Remediation.finding_id.in_([f.id for f in findings]),
                )
            )
        )
    assert queued
    assert all(r.status == RemediationState.QUEUED.value for r in queued)
    assert all(r.requested_by is None for r in queued)
