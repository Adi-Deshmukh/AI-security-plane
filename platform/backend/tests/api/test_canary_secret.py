"""Canary-secret test (D-26, T-01-36..T-01-38, SET-05, PLAT-06).

Random canary secrets are stored through the HTTP API, then every observable output is searched
for them: response bodies and headers of every GET route and of every write, validation-error
bodies, all captured log output (application logs at DEBUG and SQL logs at INFO), every
text/varchar/json/jsonb column and every bytea column in the test database.

If this test fails, fix the leaking code. Never weaken or xfail it.
"""

import base64
import io
import json
import logging
import secrets
import string
import sys
import time
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Final

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditEvent
from aiscp.findings.models import Finding
from aiscp.identity.models import User
from aiscp.main import create_app
from aiscp.providers.github.client import GitHubClient
from aiscp.repositories.dependencies import get_github_provider
from aiscp.scanner.engine import ENGINE_VERSION, PatternRuleEngine, ruleset_hash
from aiscp.scanner.normalize import normalize_file_matches
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.settings.models import Credential
from tests.api.conftest import SettingsFactory, login, make_client, override_db
from tests.api.test_route_security import api_endpoints

SETTINGS: Final = "/api/v1/settings"
CREDENTIALS: Final = f"{SETTINGS}/credentials"
AI_PROVIDER: Final = f"{SETTINGS}/ai-provider"
KINDS: Final = ("github_pat", "ai_api_key")
TEXT_TYPES: Final = ("text", "character varying", "character", "json", "jsonb")

_ALNUM: Final = string.ascii_letters + string.digits


def _random(length: int) -> str:
    return "".join(secrets.choice(_ALNUM) for _ in range(length))


def _github_canary() -> str:
    return "ghp_" + _random(36)


def _ai_canary() -> str:
    return "sk-ant-api03-" + _random(40)


def _aws_canary() -> str:
    upper_alnum = string.ascii_uppercase + string.digits
    return "AKIA" + "".join(secrets.choice(upper_alnum) for _ in range(16))


def _forms(canary: str) -> list[str]:
    """The canary and the encodings a careless serializer might use."""
    raw = canary.encode("utf-8")
    return [
        canary,
        base64.b64encode(raw).decode("ascii"),
        base64.urlsafe_b64encode(raw).decode("ascii"),
        base64.b64encode(raw).decode("ascii").rstrip("="),
        raw.hex(),
        raw.hex().upper(),
    ]


class Leaks:
    def __init__(self, canaries: Iterable[str]) -> None:
        self.forms = [form for canary in canaries for form in _forms(canary)]
        self.checked = 0

    def assert_absent(self, haystack: str, where: str) -> None:
        self.checked += 1
        for form in self.forms:
            assert form not in haystack, f"canary leaked in {where}"

    def assert_response_clean(self, response: httpx.Response, where: str) -> None:
        self.assert_absent(response.content.decode("utf-8", errors="replace"), f"{where} body")
        headers = "\n".join(f"{name}: {value}" for name, value in response.headers.multi_items())
        self.assert_absent(headers, f"{where} headers")


def _get_urls(
    app: FastAPI,
    *,
    repository_id: str,
    scan_id: str,
    finding_id: str,
    remediation_id: str,
) -> list[str]:
    """Every GET endpoint under /api with path parameters filled."""
    urls: list[str] = []
    for method, path in sorted(api_endpoints(app)):
        if method != "GET":
            continue
        if "{kind}" in path:
            urls.extend(path.replace("{kind}", kind) for kind in KINDS)
        elif "{repository_id}" in path:
            urls.append(path.replace("{repository_id}", repository_id))
        elif "{scan_id}" in path:
            filled = path.replace("{scan_id}", scan_id)
            if filled.endswith("/report"):
                urls.append(f"{filled}?format=json")
                urls.append(f"{filled}?format=markdown")
            else:
                urls.append(filled)
        elif "{finding_id}" in path:
            urls.append(path.replace("{finding_id}", finding_id))
        elif "{remediation_id}" in path:
            urls.append(path.replace("{remediation_id}", remediation_id))
        else:
            assert "{" not in path, f"unfilled path parameter in {path}"
            urls.append(path)
    return urls


def _scan_database(db: Session, leaks: Leaks, canaries: list[str]) -> None:
    columns = db.execute(
        text(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND (data_type = ANY(:text_types) "
            "OR data_type = 'bytea')"
        ),
        {"text_types": list(TEXT_TYPES)},
    ).all()
    assert any(row.table_name == "credentials" for row in columns)
    for table, column, data_type in columns:
        quoted = f'"{table}"."{column}"'
        if data_type == "bytea":
            for canary in canaries:
                hits = db.execute(
                    text(f'SELECT count(*) FROM "{table}" WHERE position(:needle IN {quoted}) > 0'),  # noqa: S608
                    {"needle": canary.encode("utf-8")},
                ).scalar_one()
                assert hits == 0, f"canary bytes found in {quoted}"
            continue
        for form in leaks.forms:
            hits = db.execute(
                text(f'SELECT count(*) FROM "{table}" WHERE {quoted}::text LIKE :pattern'),  # noqa: S608
                {"pattern": f"%{form}%"},
            ).scalar_one()
            assert hits == 0, f"canary found in {quoted}"
        leaks.checked += 1


def test_canary_secrets_never_leave_the_backend(
    make_settings: SettingsFactory,
    migrated_database: str,
    db_session: Session,
    admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The aiscp handler resolves sys.stderr at emit time. Patch it inside the test body: pytest
    # re-installs its own capture stream between the setup and call phases.
    captured_logs = io.StringIO()
    monkeypatch.setattr(sys, "stderr", captured_logs)
    app = create_app(make_settings(log_level="DEBUG"))
    override_db(app, db_session)

    def _github_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user":
            return httpx.Response(200, json={"login": "canary-user"})
        repo_payload = {
            "id": 7777,
            "name": "canary-repo",
            "full_name": "canary-org/canary-repo",
            "owner": {"login": "canary-org"},
            "clone_url": "https://github.com/canary-org/canary-repo.git",
            "html_url": "https://github.com/canary-org/canary-repo",
            "default_branch": "main",
            "private": True,
            "permissions": {"pull": True, "push": True},
        }
        if path == "/user/repos":
            return httpx.Response(200, json=[repo_payload])
        if path == "/repositories/7777":
            return httpx.Response(200, json=repo_payload)
        if path == "/repos/canary-org/canary-repo/commits":
            return httpx.Response(
                200,
                json=[
                    {
                        "sha": "0123456789abcdef0123456789abcdef01234567",
                        "commit": {
                            "message": "chore: initial",
                            "author": {"name": "Canary", "date": "2026-12-08T10:00:00Z"},
                        },
                    }
                ],
            )
        return httpx.Response(404, json={"message": "Not Found"})

    app.dependency_overrides[get_github_provider] = lambda: GitHubClient(
        transport=httpx.MockTransport(_github_handler)
    )
    sql_logger = logging.getLogger("sqlalchemy.engine")
    previous_sql_level = sql_logger.level
    sql_logger.setLevel(logging.INFO)
    try:
        client = make_client(app)
        login(client)

        gh_1, gh_2 = _github_canary(), _github_canary()
        ai_1, ai_2 = _ai_canary(), _ai_canary()
        aws_secret_canary = _aws_canary()
        canaries = [gh_1, gh_2, ai_1, ai_2, aws_secret_canary]
        leaks = Leaks(canaries)

        # --- writes: set, then replace with a second canary pair ---------------------------
        writes = [
            ("set github", client.put(f"{CREDENTIALS}/github_pat", json={"value": gh_1})),
            (
                "set ai via provider",
                client.put(
                    AI_PROVIDER,
                    json={"provider": "anthropic", "model": "claude-x", "api_key": ai_1},
                ),
            ),
            ("replace github", client.put(f"{CREDENTIALS}/github_pat", json={"value": gh_2})),
            ("replace ai", client.put(f"{CREDENTIALS}/ai_api_key", json={"value": ai_2})),
        ]
        for name, response in writes:
            assert response.status_code == 200, f"{name}: {response.status_code}"
            leaks.assert_response_clean(response, name)
        overview = client.get(SETTINGS).json()
        assert overview["github"]["status"] == "ok"
        assert overview["ai_api_key"]["status"] == "ok"

        # --- repository actions using the stored GitHub canary ------------------------------
        validate_resp = client.post("/api/v1/repositories/github/validate")
        assert validate_resp.status_code == 200
        leaks.assert_response_clean(validate_resp, "validate github")

        add_repo_resp = client.post("/api/v1/repositories", json={"provider_repo_id": 7777})
        assert add_repo_resp.status_code == 201
        leaks.assert_response_clean(add_repo_resp, "add repository")
        repo_id = add_repo_resp.json()["id"]

        sync_resp = client.post(f"/api/v1/repositories/{repo_id}/sync")
        assert sync_resp.status_code == 200
        leaks.assert_response_clean(sync_resp, "sync repository")

        # --- trigger a scan and reconcile a real finding carrying the AWS secret canary ---
        scan_resp = client.post(f"/api/v1/repositories/{repo_id}/scans", json={"mode": "full"})
        assert scan_resp.status_code == 201
        leaks.assert_response_clean(scan_resp, "trigger scan")
        scan_id = scan_resp.json()["scan"]["id"]
        scan_row = db_session.get(Scan, uuid.UUID(scan_id))
        assert scan_row is not None

        rules = default_ruleset()
        secret_rules = tuple(r for r in rules if r.is_secret)
        engine = PatternRuleEngine(rules)
        scan_res = engine.scan_text(
            "config/keys.py",
            f'AWS_KEY = "{aws_secret_canary}"\n',
            deadline=Deadline(
                monotonic_deadline=time.monotonic() + 10.0,
                should_stop=lambda: False,
            ),
        )
        normalized = normalize_file_matches(uuid.UUID(repo_id), scan_res, secret_rules=secret_rules)
        assert normalized
        t_scan = datetime.now(UTC)
        lc = ScanLifecycle(db_session, clock=lambda: t_scan)
        lc.transition(scan_row, ScanState.RUNNING, at=t_scan - timedelta(seconds=2))
        lc.complete(
            scan_row,
            ScanOutcome(
                effective_mode=ScanMode.FULL,
                commit_sha="0123456789abcdef0123456789abcdef01234567",
                before_sha=None,
                fallback_reason=None,
                tree_paths=frozenset({"config/keys.py"}),
                scanned_paths=frozenset({"config/keys.py"}),
                deleted_paths=frozenset(),
                active_rule_ids=frozenset(r.id for r in rules),
                findings=tuple(normalized),
                file_errors=(),
                files_skipped=0,
                engine_version=ENGINE_VERSION,
                ruleset_hash=ruleset_hash(rules),
                config_snapshot={},
            ),
            at=t_scan,
        )
        db_session.commit()
        finding_row = db_session.scalar(
            select(Finding).where(Finding.repository_id == uuid.UUID(repo_id))
        )
        assert finding_row is not None
        finding_id = str(finding_row.id)

        # --- request an AI fix (queued only; the API never calls the provider) -------------
        fix_resp = client.post(f"/api/v1/findings/{finding_id}/remediations")
        assert fix_resp.status_code == 201, fix_resp.text
        leaks.assert_response_clean(fix_resp, "request remediation")
        remediation_id = fix_resp.json()["id"]

        # --- every GET route ---------------------------------------------------------------
        urls = _get_urls(
            app,
            repository_id=repo_id,
            scan_id=scan_id,
            finding_id=finding_id,
            remediation_id=remediation_id,
        )
        assert f"{CREDENTIALS}/github_pat" in urls
        assert SETTINGS in urls
        for url in urls:
            response = client.get(url)
            assert response.status_code < 500, f"GET {url}: {response.status_code}"
            leaks.assert_response_clean(response, f"GET {url}")

        # --- invalid requests carrying the canary -----------------------------------------
        invalid = [
            client.put(f"{CREDENTIALS}/github_pat", json={"value": gh_2, "extra": gh_2}),
            client.put(f"{CREDENTIALS}/github_pat", json={"value": gh_2, gh_2: "x"}),
            client.put(
                f"{CREDENTIALS}/github_pat",
                content=('{"value": "' + gh_2 + '"').encode("utf-8"),
                headers={"Content-Type": "application/json"},
            ),
            client.put(f"{CREDENTIALS}/github_pat", json={"value": gh_2 * 200}),
            client.put(f"{CREDENTIALS}/unknown_kind", json={"value": gh_2}),
            client.post(
                "/api/v1/repositories",
                json={"clone_url": f"https://{gh_2}@github.com/canary-org/canary-repo.git"},
            ),
            client.put(
                AI_PROVIDER, json={"provider": "not-a-provider", "model": "m", "api_key": ai_2}
            ),
            client.put(
                AI_PROVIDER,
                json={"provider": "openai_compatible", "model": "m", "api_key": ai_2},
            ),
            client.put(
                AI_PROVIDER,
                json={
                    "provider": "openai",
                    "model": "m",
                    "base_url": f"https://user:{ai_2}@example.com",
                    "api_key": ai_2,
                },
            ),
        ]
        for index, response in enumerate(invalid):
            assert response.status_code == 422, f"invalid[{index}]: {response.status_code}"
            assert response.headers["content-type"].startswith("application/problem+json")
            leaks.assert_response_clean(response, f"invalid[{index}]")

        # --- database: plaintext columns, bytea columns, audit metadata ---------------------
        db_session.expire_all()
        _scan_database(db_session, leaks, canaries)
        ciphertexts = list(db_session.scalars(select(Credential.ciphertext)))
        assert len(ciphertexts) == 2
        for blob in ciphertexts:
            for canary in canaries:
                assert canary.encode("utf-8") not in blob
        audit_metadata = list(db_session.scalars(select(AuditEvent.metadata_)))
        assert audit_metadata, "expected audit events for the writes"
        leaks.assert_absent(json.dumps(audit_metadata), "audit metadata")

        # --- removal ------------------------------------------------------------------------
        for kind in KINDS:
            response = client.delete(f"{CREDENTIALS}/{kind}")
            assert response.status_code == 204
            leaks.assert_response_clean(response, f"DELETE {kind}")
            missing = client.delete(f"{CREDENTIALS}/{kind}")
            assert missing.status_code == 404
            leaks.assert_response_clean(missing, f"DELETE {kind} again")
    finally:
        sql_logger.setLevel(previous_sql_level)

    # --- logs ---------------------------------------------------------------------------------
    output = captured_logs.getvalue()
    assert "credential_written" in output, "log capture did not see application logs"
    assert "sqlalchemy.engine" in output, "log capture did not see SQL logs"
    leaks.assert_absent(output, "captured logs")
    assert leaks.checked > 20
