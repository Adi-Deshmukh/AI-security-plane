"""Unit tests for the guarded, test-only fake remediation LLM (devtools)."""

from __future__ import annotations

import threading

import pytest

from aiscp.ai.client import CallBudget, LLMCancelledError
from aiscp.devtools.fake_remediation_llm import (
    FAKE_PROVENANCE,
    FakeRemediationLLMClient,
)
from aiscp.remediation.prompt import build_remediation_prompt
from aiscp.remediation.proposal import ProposalInvalid, RemediationProposal, parse_proposal
from aiscp.remediation.window import build_window
from aiscp.scanner.rules import default_ruleset

FILE_TEXT = "\n".join(f"line_{n} = {n}" for n in range(1, 11)) + "\n"
FILE_PATH = "src/app/config.py"
FINDING_LINE = 4


def _prompt() -> tuple[str, str]:
    window = build_window(
        FILE_TEXT,
        finding_line=FINDING_LINE,
        finding_end_line=FINDING_LINE,
        context_lines=5,
        max_span_lines=40,
        secret_rules=tuple(r for r in default_ruleset() if r.is_secret),
    )
    return build_remediation_prompt(
        file_path=FILE_PATH,
        window=window,
        rule_id="SEC-AWS-KEY",
        rule_name="Hardcoded AWS access key ID",
        category="secrets",
        cwe="CWE-798",
        severity="critical",
        description="Pattern may indicate a hardcoded AWS access key ID.",
        remediation_hint="Move AWS credentials to environment variables.",
        nonce="0123456789abcdef",
    )


def _budget(stop: threading.Event | None = None) -> CallBudget:
    return CallBudget.starting_now(5.0, 60.0, stop=stop)


def test_provenance_is_the_fake_label() -> None:
    assert FAKE_PROVENANCE == ("test-fake", "fake-remediation-1")


def test_reply_parses_to_a_proposal_for_the_prompt_path_and_lines() -> None:
    sleeps: list[float] = []
    system, user = _prompt()
    raw = FakeRemediationLLMClient(sleep=sleeps.append).complete_json(
        system=system, user=user, budget=_budget()
    )
    proposal = parse_proposal(raw)
    assert isinstance(proposal, RemediationProposal)
    assert proposal.file_path == FILE_PATH
    assert proposal.start_line == FINDING_LINE
    assert proposal.end_line == FINDING_LINE
    assert sleeps == [0.25] * 16


def test_cancellation_stops_the_sleep_loop() -> None:
    stop = threading.Event()
    calls = {"n": 0}

    def sleep(_seconds: float) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            stop.set()

    system, user = _prompt()
    with pytest.raises(LLMCancelledError):
        FakeRemediationLLMClient(sleep=sleep).complete_json(
            system=system, user=user, budget=_budget(stop)
        )
    assert calls["n"] == 2


def test_prompt_without_markers_returns_not_json() -> None:
    raw = FakeRemediationLLMClient(sleep=lambda _s: None).complete_json(
        system="system", user="no markers here", budget=_budget()
    )
    assert raw == "not json"
    assert isinstance(parse_proposal(raw), ProposalInvalid)


def test_close_is_a_no_op() -> None:
    FakeRemediationLLMClient().close()


def test_factory_ignores_runtime_and_returns_a_fake() -> None:
    from aiscp.ai.types import AiProviderRuntime
    from aiscp.core.config import load_settings
    from aiscp.devtools.fake_remediation_llm import fake_remediation_client_factory
    from pydantic import SecretStr

    runtime = AiProviderRuntime(
        provider="openai", model="gpt-real", base_url=None, api_key=SecretStr("sk-real")
    )
    client = fake_remediation_client_factory(runtime, load_settings())
    assert isinstance(client, FakeRemediationLLMClient)
    assert (client.provider, client.model) == FAKE_PROVENANCE
