"""Worker integration tests for the hybrid LLM-led scanner (quick task 261209-0o7).

Real DB and git fixture; the AI provider is an ``httpx.MockTransport``. A random canary AI key
is stored through ``CredentialService`` and must only ever appear in the outbound auth header.
"""

from __future__ import annotations

import io
import json
import secrets
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from aiscp.ai.client import LLMClient, build_llm_client
from aiscp.ai.types import AiProviderRuntime
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory
from aiscp.core.logging import configure_logging
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding, FindingHistory, FindingStatus
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanFileError, ScanMode, ScanState
from aiscp.scans.service import ScanService
from aiscp.settings.models import AIProviderConfig
from aiscp.settings.repository import AIProviderConfigRepository
from aiscp.settings.service import CredentialService
from aiscp.worker.pipeline import ScanPipeline
from aiscp.worker.runner import ScanWorker
from tests.unit.gitsource.conftest import make_repo

CANARY_AWS = "AKIACANARYTEST000001"
SQL_LINE = 'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")'


class ProviderRecorder:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.auth_headers: list[str] = []
        self.bodies: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.auth_headers.append(request.headers.get("authorization", ""))
        self.bodies.append(request.content.decode())
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "nope"})
        user = json.loads(request.content)["messages"][1]["content"]
        verdicts = [{"hint_id": "h1", "verdict": "confirmed"}] if "hint_id=h1" in user else []
        content = json.dumps({"findings": [], "hint_verdicts": verdicts})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def _settings(valid_env: dict[str, str], test_database_url: str, tmp_path: Path) -> Settings:
    (tmp_path / "workdirs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "fixtures").mkdir(parents=True, exist_ok=True)
    return load_settings(
        database_url=test_database_url,
        scan_workdir_root=tmp_path / "workdirs",
        scan_clone_source_override_dir=tmp_path / "fixtures",
    )


def _fixture_repo(tmp_path: Path, repo: Repository) -> None:
    bare, _ = make_repo(
        tmp_path,
        [{"app.py": SQL_LINE + "\n", "secret.py": f'AWS = "{CANARY_AWS}"\n'}],
        name=f"{repo.name}_tmp.git",
    )
    bare.rename(tmp_path / "fixtures" / f"{repo.owner}__{repo.name}.git")


def _pipeline(settings: Settings, recorder: ProviderRecorder) -> ScanPipeline:
    transport = httpx.MockTransport(recorder)

    def factory(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        return build_llm_client(runtime, s, transport=transport, sleep=lambda _x: None)

    return ScanPipeline(settings, llm_client_factory=factory)


def _run_scan(
    factory: SessionFactory,
    settings: Settings,
    scope: Scope,
    repo_id: uuid.UUID,
    pipeline: ScanPipeline,
) -> uuid.UUID:
    with factory() as session:
        scan_id = ScanService(session, settings).trigger(scope, repo_id, mode=ScanMode.FULL).scan.id
        session.commit()
    worker = ScanWorker(
        settings, factory, pipeline=pipeline, worker_id="w-ai", stop_event=threading.Event()
    )
    assert worker.run_once() is True
    return scan_id


@pytest.fixture
def ai_config(
    committed_session_factory: SessionFactory, default_org_id: uuid.UUID
) -> Iterator[Callable[[Scope, str], None]]:
    """Store an AI provider config + key; restore the previous state afterwards."""
    with committed_session_factory() as session:
        existing = AIProviderConfigRepository(session).get(default_org_id)
        saved = None if existing is None else (existing.provider, existing.model, existing.base_url)
    used_scopes: list[Scope] = []

    def _configure(scope: Scope, key: str) -> None:
        used_scopes.append(scope)
        with committed_session_factory() as session:
            row = AIProviderConfigRepository(session).get(default_org_id)
            if row is None:
                session.add(
                    AIProviderConfig(
                        id=uuid.uuid7(),
                        organization_id=default_org_id,
                        provider="openai",
                        model="gpt-test",
                        base_url=None,
                    )
                )
            else:
                row.provider, row.model, row.base_url = "openai", "gpt-test", None
            CredentialService(session, load_settings()).put(scope, "ai_api_key", SecretStr(key))
            session.commit()

    yield _configure

    with committed_session_factory() as session:
        row = AIProviderConfigRepository(session).get(default_org_id)
        if row is not None:
            if saved is None:
                session.delete(row)
            else:
                row.provider, row.model, row.base_url = saved
        if used_scopes:
            CredentialService(session, load_settings()).remove(used_scopes[0], "ai_api_key")
        session.commit()


def _row_dumps(factory: SessionFactory, org_id: uuid.UUID) -> str:
    parts: list[str] = []
    with factory() as session:
        for table in ("scans", "findings", "scan_file_errors", "audit_events"):
            rows = session.execute(
                text(f"SELECT row_to_json(t)::text FROM {table} t WHERE organization_id = :org"),  # noqa: S608
                {"org": org_id},
            ).scalars()
            parts.extend(rows)
    return "\n".join(parts)


def test_worker_runs_ai_stage_and_never_leaks_key(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    ai_config: Callable[[Scope, str], None],
    default_org_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(valid_env, test_database_url, tmp_path)
    scope, repo = committed_repository(name="ai-ran")
    _fixture_repo(tmp_path, repo)
    canary_key = "sk-canary" + secrets.token_hex(16)
    ai_config(scope, canary_key)
    recorder = ProviderRecorder()

    log_buf = io.StringIO()
    configure_logging(settings)
    monkeypatch.setattr("sys.stderr", log_buf)
    scan_id = _run_scan(
        committed_session_factory, settings, scope, repo.id, _pipeline(settings, recorder)
    )

    with committed_session_factory() as session:
        scan = session.get(Scan, scan_id)
        repo_row = session.get(Repository, repo.id)
        assert scan is not None
        assert repo_row is not None
        assert scan.status == ScanState.COMPLETED.value
        assert scan.ai_status == "ran"
        assert scan.ai_summary is not None
        assert scan.ai_summary["provider"] == "openai"
        assert scan.ai_summary["model"] == "gpt-test"
        assert scan.ai_summary["prompt_version"]
        assert scan.ai_summary["files_analyzed"] == 2
        assert scan.scanner == "aiscp-llm+aiscp-pattern-rules"
        assert repo_row.last_scan_ai_status == "ran"
        findings = list(session.scalars(select(Finding).where(Finding.repository_id == repo.id)))
        by = {(f.file_path, f.scanner) for f in findings}
        assert by == {("app.py", "aiscp-llm"), ("secret.py", "aiscp-pattern-rules")}
        llm = next(f for f in findings if f.scanner == "aiscp-llm")
        assert llm.evidence_key is not None

    # The key was used (outbound header only) and appears nowhere else.
    assert recorder.auth_headers == [f"Bearer {canary_key}"] * 2
    assert all(canary_key not in body and CANARY_AWS not in body for body in recorder.bodies)
    assert canary_key not in log_buf.getvalue()
    assert "scan.pipeline.completed" in log_buf.getvalue()
    assert canary_key not in _row_dumps(committed_session_factory, default_org_id)


def test_worker_without_ai_config_is_not_configured(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    default_org_id: uuid.UUID,
) -> None:
    with committed_session_factory() as session:
        assert AIProviderConfigRepository(session).get(default_org_id) is None
    settings = _settings(valid_env, test_database_url, tmp_path)
    scope, repo = committed_repository(name="ai-none")
    _fixture_repo(tmp_path, repo)
    recorder = ProviderRecorder()
    scan_id = _run_scan(
        committed_session_factory, settings, scope, repo.id, _pipeline(settings, recorder)
    )
    with committed_session_factory() as session:
        scan = session.get(Scan, scan_id)
        repo_row = session.get(Repository, repo.id)
        assert scan is not None
        assert repo_row is not None
        assert scan.status == ScanState.COMPLETED.value
        assert scan.ai_status == "not_configured"
        assert scan.scanner == "aiscp-pattern-rules"
        assert repo_row.last_scan_ai_status == "not_configured"
    assert recorder.auth_headers == []


def test_provider_401_keeps_regex_findings_open(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    committed_session_factory: SessionFactory,
    committed_repository: Callable[..., tuple[Scope, Repository]],
    ai_config: Callable[[Scope, str], None],
) -> None:
    settings = _settings(valid_env, test_database_url, tmp_path)
    scope, repo = committed_repository(name="ai-401")
    _fixture_repo(tmp_path, repo)
    recorder = ProviderRecorder(status=401)

    # Scan 1: no AI configured -> open regex SAST finding.
    _run_scan(committed_session_factory, settings, scope, repo.id, _pipeline(settings, recorder))
    with committed_session_factory() as session:
        sast = session.scalars(
            select(Finding).where(Finding.repository_id == repo.id, Finding.file_path == "app.py")
        ).one()
        assert sast.scanner == "aiscp-pattern-rules"
        sast_id = sast.id

    # Scan 2: AI configured but the provider rejects the key.
    ai_config(scope, "sk-canary" + secrets.token_hex(16))
    scan2 = _run_scan(
        committed_session_factory, settings, scope, repo.id, _pipeline(settings, recorder)
    )
    assert len(recorder.auth_headers) == 1  # 401 stops all further provider calls
    with committed_session_factory() as session:
        scan = session.get(Scan, scan2)
        assert scan is not None
        assert scan.status == ScanState.COMPLETED.value
        assert scan.ai_status == "auth_failed"
        codes = set(
            session.scalars(select(ScanFileError.code).where(ScanFileError.scan_id == scan2))
        )
        assert codes == {"ai_error"}
        row = session.get(Finding, sast_id)
        assert row is not None
        assert row.status == FindingStatus.OPEN.value
        fixed = session.scalars(
            select(FindingHistory).where(
                FindingHistory.finding_id == sast_id,
                FindingHistory.to_status == FindingStatus.FIXED.value,
            )
        ).all()
        assert fixed == []
