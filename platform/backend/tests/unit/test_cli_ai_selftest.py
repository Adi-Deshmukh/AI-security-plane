"""``aiscp ai-selftest`` with a fake provider client (quick task 261209-0o7). No DB, no network."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from aiscp import cli
from aiscp.ai import selftest
from aiscp.ai.client import CallBudget, LLMAuthError, LLMClient, LLMTransientError
from aiscp.ai.types import AiProviderRuntime, AiResolution, AiStatus, AiUnavailable
from aiscp.core.config import Settings

CANARY_KEY = "sk-canary-selftest-0123456789abcdef"


class FakeClient:
    provider = "openai"
    model = "gpt-fake"

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.users: list[str] = []
        self.closed = False

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.users.append(user)
        if self.error is not None:
            raise self.error
        findings = []
        if "sql_injection.py" in user:
            findings.append(
                {
                    "title": "SQL injection via string concatenation",
                    "category": "injection",
                    "cwe": "CWE-89",
                    "severity": "high",
                    "start_line": 4,
                    "end_line": 4,
                    "evidence": '"SELECT * FROM users WHERE name = \'" + username',
                    "description": "d",
                    "remediation": "r",
                }
            )
            findings.append(  # hallucinated line: rejected by grounding
                {
                    "title": "Made up",
                    "category": "injection",
                    "cwe": None,
                    "severity": "low",
                    "start_line": 99,
                    "end_line": 99,
                    "evidence": "does not exist anywhere",
                }
            )
        verdicts = [{"hint_id": "h1", "verdict": "confirmed"}] if "hint_id=h1" in user else []
        return json.dumps({"findings": findings, "hint_verdicts": verdicts})

    def close(self) -> None:
        self.closed = True


@contextlib.contextmanager
def _no_db(_settings: Settings) -> Iterator[object]:
    yield object()


def _patch(
    monkeypatch: pytest.MonkeyPatch, resolution: AiResolution, client: FakeClient | None
) -> None:
    monkeypatch.setattr(selftest, "session_scope", _no_db)
    monkeypatch.setattr(selftest, "resolve_ai_runtime", lambda _s, _set, _scope: resolution)

    def factory(_runtime: AiProviderRuntime, _settings: Settings) -> LLMClient:
        assert client is not None
        return client

    monkeypatch.setattr(selftest, "_client_factory", factory)


RUNTIME = AiProviderRuntime(
    provider="openai", model="gpt-fake", base_url=None, api_key=SecretStr(CANARY_KEY)
)


def test_selftest_prints_grounded_results_without_key(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    _patch(monkeypatch, RUNTIME, client)
    assert cli.main(["ai-selftest"]) == 0
    captured = capsys.readouterr()
    assert "provider: openai" in captured.out
    assert "model: gpt-fake" in captured.out
    assert "prompt_version: " in captured.out
    assert "selftest/sql_injection.py: " in captured.out
    assert "grounding-rejected 1" in captured.out
    assert "llm:CWE-89 line 4 [high]" in captured.out
    assert len(client.users) == 3
    assert client.closed
    assert CANARY_KEY not in captured.out + captured.err


def test_selftest_json_output(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch(monkeypatch, RUNTIME, FakeClient())
    assert cli.main(["ai-selftest", "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["provider"] == "openai"
    assert data["model"] == "gpt-fake"
    assert data["snippets"][0]["path"] == "selftest/sql_injection.py"
    assert data["snippets"][0]["findings_rejected"] == 1
    assert CANARY_KEY not in out


@pytest.mark.parametrize("status", [AiStatus.NOT_CONFIGURED, AiStatus.KEY_UNDECRYPTABLE])
def test_selftest_not_configured_exits_2(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: AiStatus,
) -> None:
    _patch(monkeypatch, AiUnavailable(status), None)
    assert cli.main(["ai-selftest"]) == 2
    assert "AI provider is not configured" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("error", "code"),
    [(LLMAuthError(status_code=401), 3), (LLMTransientError(status_code=503), 1)],
)
def test_selftest_provider_errors(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    code: int,
) -> None:
    client = FakeClient(error)
    _patch(monkeypatch, RUNTIME, client)
    assert cli.main(["ai-selftest"]) == code
    captured = capsys.readouterr()
    assert CANARY_KEY not in captured.out + captured.err
    assert client.closed


def test_selftest_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        cli.main(["ai-selftest", "--help"])
    assert info.value.code == 0
    assert "ai-selftest" in capsys.readouterr().out


class EmptyClient(FakeClient):
    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.users.append(user)
        return json.dumps({"findings": [], "hint_verdicts": []})


@pytest.mark.parametrize("as_json", [False, True])
def test_selftest_without_any_grounded_finding_exits_4(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    as_json: bool,
) -> None:
    """Review WR-10: no detection in known-vulnerable snippets is not a successful self-test."""
    client = EmptyClient()
    _patch(monkeypatch, RUNTIME, client)
    argv = ["ai-selftest", "--json"] if as_json else ["ai-selftest"]
    assert cli.main(argv) == 4
    captured = capsys.readouterr()
    assert "No grounded finding in any known-vulnerable snippet." in captured.err
    if as_json:
        assert len(json.loads(captured.out)["snippets_without_findings"]) == 3
    else:
        assert "no grounded finding: selftest/sql_injection.py" in captured.out
    assert CANARY_KEY not in captured.out + captured.err
