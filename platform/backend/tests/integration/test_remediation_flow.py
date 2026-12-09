"""Phase 4 happy-path slice: request a fix -> worker proposes it -> operator accepts it.

The API runs on the rollback-scoped ``db_session``. The worker gets its own sessions bound to the
same connection (``join_transaction_mode="create_savepoint"``), so it sees what the API wrote and
everything is rolled back after the test. The LLM is a fake injected through
``llm_client_factory``; no provider is ever contacted.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.ai.client import CallBudget, LLMClient
from aiscp.ai.types import AiProviderRuntime
from aiscp.core.config import Settings
from aiscp.findings.models import Finding
from aiscp.identity.service import AdminBootstrapService
from aiscp.main import create_app
from aiscp.remediation.prompt import REMEDIATION_PROMPT_VERSION
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.worker.remediation_runner import RemediationWorker
from tests.api.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    ORIGIN,
    login,
    make_client,
    override_db,
)
from tests.unit.gitsource.conftest import make_repo

pytestmark = pytest.mark.db

CANARY_AWS = "AKIACANARYFLOW000001"
FINDING_LINE = 30
CONTEXT_LINES = 5
FILE_PATH = "app/config.py"
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def _file_text() -> str:
    lines = [f"value_{n:03d} = {n}" for n in range(1, 61)]
    lines[FINDING_LINE - 1] = f'AWS_KEY = "{CANARY_AWS}"'
    return "\n".join(lines) + "\n"


class RecordingLLM:
    """Fake ``LLMClient`` that records each prompt and returns a canned reply."""

    provider = "fake"
    model = "fake-model"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[tuple[str, str]] = []
        self.closed = False

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.prompts.append((system, user))
        return self.reply

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def flow_settings(test_database_url: str, migrated_database: str, tmp_path: Path) -> Settings:
    (tmp_path / "workdirs").mkdir()
    (tmp_path / "fixtures").mkdir()
    key = base64.b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        _env_file=None,
        env="test",
        database_url=SecretStr(test_database_url),
        encryption_keys=SecretStr(f"k1:{key}"),
        active_key_id="k1",
        session_secret=SecretStr("flow-session-secret-" + key),
        allowed_origins=[ORIGIN],
        allowed_hosts=["localhost", "127.0.0.1"],
        cookie_secure=False,
        scan_workdir_root=tmp_path / "workdirs",
        scan_clone_source_override_dir=tmp_path / "fixtures",
        remediation_context_lines=CONTEXT_LINES,
        remediation_lease_seconds=120,
        remediation_auto_publish=False,
    )


def test_request_worker_propose_accept(
    flow_settings: Settings,
    db_session: Session,
    default_org_id: uuid.UUID,
    tmp_path: Path,
) -> None:
    app = create_app(flow_settings)
    override_db(app, db_session)
    client: TestClient = make_client(app)
    AdminBootstrapService(db_session).create_admin(ADMIN_EMAIL, ADMIN_PASSWORD)
    db_session.commit()
    login(client)

    response = client.put(
        "/api/v1/settings/ai-provider",
        json={"provider": "openai", "model": "gpt-flow", "api_key": "sk-flow-" + "a" * 32},
    )
    assert response.status_code == 200, response.text

    repo = Repository(
        id=uuid.uuid7(),
        organization_id=default_org_id,
        provider="github",
        provider_repo_id=880001,
        owner="acme",
        name="flow-repo",
        full_name="acme/flow-repo",
        clone_url="https://github.com/acme/flow-repo.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    db_session.add(repo)
    db_session.flush()
    bare, shas = make_repo(tmp_path, [{FILE_PATH: _file_text()}], name="flow_tmp.git")
    bare.rename(tmp_path / "fixtures" / "acme__flow-repo.git")
    finding_id = uuid.uuid7()
    db_session.add(
        Finding(
            id=finding_id,
            organization_id=default_org_id,
            repository_id=repo.id,
            fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
            rule_id="SEC-AWS-KEY",
            rule_name="Hardcoded AWS access key ID",
            category="secrets",
            cwe="CWE-798",
            severity="critical",
            scanner=SCANNER_NAME,
            file_path=FILE_PATH,
            line=FINDING_LINE,
            end_line=FINDING_LINE,
            description="Pattern may indicate a hardcoded AWS access key ID.",
            evidence="AWS_KEY = [REDACTED]",
            remediation="Move AWS credentials to environment variables.",
            commit_sha=shas[0],
            first_seen_at=NOW,
            last_seen_at=NOW,
            status="open",
            status_changed_at=NOW,
        )
    )
    db_session.commit()

    response = client.post(f"/api/v1/findings/{finding_id}/remediations")
    assert response.status_code == 201, response.text
    remediation_id = response.json()["id"]

    fake = RecordingLLM(
        json.dumps(
            {
                "file_path": FILE_PATH,
                "start_line": FINDING_LINE,
                "end_line": FINDING_LINE,
                "replacement": 'AWS_KEY = os.environ["AWS_ACCESS_KEY_ID"]',
                "explanation": "Read the key from the environment; rotate the exposed key.",
                "confidence": "high",
            }
        )
    )

    def factory(runtime: AiProviderRuntime, settings: Settings) -> LLMClient:
        return fake

    connection = db_session.get_bind()
    worker = RemediationWorker(
        flow_settings,
        lambda: Session(bind=connection, join_transaction_mode="create_savepoint"),
        worker_id="w-flow",
        stop_event=threading.Event(),
        llm_client_factory=factory,
    )
    assert worker.run_once() is True
    assert fake.closed is True

    # The prompt holds a redacted window only: no secret, nothing outside +/- context lines.
    assert len(fake.prompts) == 1
    system, user = fake.prompts[0]
    assert CANARY_AWS not in system + user
    assert f"value_{FINDING_LINE - CONTEXT_LINES:03d} " in user
    assert f"value_{FINDING_LINE + CONTEXT_LINES:03d} " in user
    assert f"value_{FINDING_LINE - CONTEXT_LINES - 1:03d} " not in user
    assert f"value_{FINDING_LINE + CONTEXT_LINES + 1:03d} " not in user

    response = client.get(f"/api/v1/findings/{finding_id}/remediations")
    assert response.status_code == 200, response.text
    current = response.json()["current"]
    assert current["id"] == remediation_id
    assert current["status"] == "proposed"
    assert current["reason_code"] is None
    diff = current["diff"]
    assert diff.startswith(f"--- a/{FILE_PATH}\n")
    assert current["diff_sha256"] == hashlib.sha256(diff.encode("utf-8")).hexdigest()
    assert len(current["blob_sha"]) == 40
    assert all(c in "0123456789abcdef" for c in current["blob_sha"])
    assert current["prompt_version"] == REMEDIATION_PROMPT_VERSION
    assert current["provider"] == "openai"
    assert current["model"] == "gpt-flow"
    assert current["edit_start_line"] == FINDING_LINE
    assert current["edit_end_line"] == FINDING_LINE
    assert "rotate" in current["explanation"]
    results = {check["name"]: check["result"] for check in current["checks"]}
    assert results == {
        "patch_guards": "passed",
        "originating_rule": "passed",
        "new_findings": "passed",
    }
    assert current["validation_notice"] == "No sandbox or runtime validation was performed."
    assert current["static_only"] is True
    assert current["accept_allowed"] is True

    response = client.post(f"/api/v1/remediations/{remediation_id}/accept")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted"

    db_session.expire_all()
    status = db_session.scalar(select(Finding.status).where(Finding.id == finding_id))
    assert status == "open"
