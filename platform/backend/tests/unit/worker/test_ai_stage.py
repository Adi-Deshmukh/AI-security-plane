"""DB-free tests for the worker AI stage (quick task 261209-0o7).

Uses a fake LLM client factory; no provider is ever called.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable

import pytest
from pydantic import SecretStr

from aiscp.ai.client import (
    CallBudget,
    LLMAuthError,
    LLMClient,
    LLMRequestError,
    LLMTransientError,
)
from aiscp.ai.types import (
    AI_NOTICES,
    LLM_SCANNER_NAME,
    AiProviderRuntime,
    AiStatus,
    AiUnavailable,
)
from aiscp.core.config import Settings, load_settings
from aiscp.scanner.engine import SCANNER_NAME, PatternRuleEngine
from aiscp.scanner.normalize import NormalizedFinding, normalize_file_matches
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline, FileScanResult, Rule, ScanAborted
from aiscp.worker.ai_stage import AI_TRIAGE_NOTE, AiCandidate, AiStageResult, run_ai_stage

REPO_ID = uuid.UUID("01970000-0000-7000-8000-000000000222")
RULES = default_ruleset()
SECRET_RULES: tuple[Rule, ...] = tuple(r for r in RULES if r.is_secret)
SAST_ENGINE = PatternRuleEngine([r for r in RULES if not r.is_secret])
RUNTIME = AiProviderRuntime(
    provider="openai", model="fake-model", base_url=None, api_key=SecretStr("sk-unused-in-fake")
)

VULN = 'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")\n'
CLEAN = "def ok():\n    return 1\n"

Responder = Callable[[str], str | Exception]


def prompt_path(user: str) -> str:
    """The file path from the nonce-delimited path block (line 2 of the user prompt)."""
    value = json.loads(user.splitlines()[1])
    assert isinstance(value, str)
    return value


class FakeClient:
    provider = "openai"
    model = "fake-model"

    def __init__(self, responder: Responder) -> None:
        self._responder = responder
        self.paths: list[str] = []
        self.closed = False
        self._lock = threading.Lock()

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        path = prompt_path(user)
        with self._lock:
            self.paths.append(path)
        result = self._responder(path)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self) -> None:
        self.closed = True


def _factory(client: FakeClient) -> Callable[[AiProviderRuntime, Settings], LLMClient]:
    def build(runtime: AiProviderRuntime, settings: Settings) -> LLMClient:
        return client

    return build


def _confirm_all(path: str) -> str:
    return json.dumps(
        {"findings": [], "hint_verdicts": [{"hint_id": "h1", "verdict": "confirmed"}]}
    )


def _empty(path: str) -> str:
    return json.dumps({"findings": [], "hint_verdicts": []})


def _candidate(path: str, text: str) -> AiCandidate:
    deadline = Deadline(time.monotonic() + 60, lambda: False)
    res = SAST_ENGINE.scan_text(path, text, deadline=deadline)
    findings = normalize_file_matches(
        REPO_ID, FileScanResult(path=path, matches=res.matches), secret_rules=SECRET_RULES
    )
    return AiCandidate(path=path, text=text, sast_hits=res.matches, sast_findings=tuple(findings))


@pytest.fixture
def settings(valid_env: dict[str, str]) -> Settings:
    return load_settings()


def _deadline(seconds: float = 3600.0, stop: Callable[[], bool] = lambda: False) -> Deadline:
    return Deadline(time.monotonic() + seconds, stop)


def _run(
    settings: Settings,
    candidates: list[AiCandidate],
    client: FakeClient,
    *,
    deadline: Deadline | None = None,
    ignored: frozenset[str] = frozenset(),
    resolution: AiProviderRuntime | AiUnavailable = RUNTIME,
    skipped_over_char_cap: int = 0,
) -> AiStageResult:
    return run_ai_stage(
        resolution=resolution,
        candidates=candidates,
        skipped_over_char_cap=skipped_over_char_cap,
        repository_id=REPO_ID,
        secret_rules=SECRET_RULES,
        min_severity="info",
        settings=settings,
        deadline=deadline or _deadline(),
        client_factory=_factory(client),
        ignored_fingerprints=ignored,
    )


def _regex_fps(c: AiCandidate) -> set[str]:
    return {f.fingerprint for f in c.sast_findings}


def _fps(findings: tuple[NormalizedFinding, ...]) -> set[str]:
    return {f.fingerprint for f in findings}


def test_unavailable_returns_regex_findings_and_notice(settings: Settings) -> None:
    client = FakeClient(_confirm_all)
    cands = [_candidate("a.py", VULN), _candidate("b.py", CLEAN)]
    result = _run(settings, cands, client, resolution=AiUnavailable(AiStatus.NOT_CONFIGURED))
    assert client.paths == []
    assert result.summary.status == AiStatus.NOT_CONFIGURED
    assert result.summary.notices == (AI_NOTICES[AiStatus.NOT_CONFIGURED],)
    assert _fps(result.findings) == _regex_fps(cands[0])
    assert all(f.scanner == SCANNER_NAME for f in result.findings)
    assert result.hint_fingerprints == frozenset()
    assert result.file_errors == ()


def test_all_analyzed_confirmed_hint_becomes_llm_finding(settings: Settings) -> None:
    client = FakeClient(_confirm_all)
    cands = [_candidate("a.py", VULN), _candidate("b.py", CLEAN)]
    result = _run(settings, cands, client)
    assert sorted(client.paths) == ["a.py", "b.py"]
    assert client.closed
    assert result.summary.status == AiStatus.RAN
    assert result.summary.files_analyzed == 2
    assert result.summary.hints_confirmed == 1
    assert result.summary.provider == "openai"
    assert result.summary.model == "fake-model"
    assert result.summary.prompt_version
    assert [f.scanner for f in result.findings] == [LLM_SCANNER_NAME]
    assert result.hint_fingerprints == frozenset(_regex_fps(cands[0]))


def test_cap_prioritizes_hint_files_and_skips_rest(settings: Settings) -> None:
    capped = settings.model_copy(update={"scan_ai_max_files": 2})
    client = FakeClient(_empty)
    cands = [
        _candidate("a_clean.py", CLEAN),
        _candidate("z_vuln.py", VULN),
        _candidate("b_clean.py", CLEAN),
        _candidate("m_vuln.py", VULN),
        _candidate("c_clean.py", CLEAN),
    ]
    result = _run(capped, cands, client)
    assert sorted(client.paths) == ["m_vuln.py", "z_vuln.py"]
    assert result.summary.status == AiStatus.PARTIAL
    assert result.summary.files_skipped == 3
    assert "AI analysis skipped 3 files (per-scan limit 2)" in result.summary.notices


def test_char_cap_skips_are_reported(settings: Settings) -> None:
    client = FakeClient(_empty)
    result = _run(settings, [_candidate("a.py", CLEAN)], client, skipped_over_char_cap=1)
    assert result.summary.status == AiStatus.PARTIAL
    assert result.summary.files_skipped == 1
    assert any("larger than" in n for n in result.summary.notices)


def test_auth_error_stops_all_calls_and_keeps_regex(settings: Settings) -> None:
    one = settings.model_copy(update={"scan_ai_concurrency": 1})
    client = FakeClient(lambda _p: LLMAuthError(status_code=401))
    cands = [_candidate(f"v{i}.py", VULN) for i in range(4)] + [_candidate("c.py", CLEAN)]
    result = _run(one, cands, client)
    assert len(client.paths) == 1
    assert result.summary.status == AiStatus.AUTH_FAILED
    assert AI_NOTICES[AiStatus.AUTH_FAILED] in result.summary.notices
    assert result.summary.files_analyzed == 0
    assert {e.path for e in result.file_errors} == {c.path for c in cands}
    assert all(e.code == "ai_error" for e in result.file_errors)
    # INVARIANT: every not-analyzed file keeps its regex findings and adds no hint fingerprints.
    expected: set[str] = set()
    for c in cands:
        expected |= _regex_fps(c)
    assert _fps(result.findings) == expected
    assert result.hint_fingerprints == frozenset()


def test_auth_error_discards_in_flight_results(settings: Settings) -> None:
    gate = threading.Event()

    def responder(path: str) -> str | Exception:
        if path == "a.py":
            # Still in flight when b.py's 401 arrives; its success must be discarded.
            gate.wait(5)
            time.sleep(0.2)
            return _confirm_all(path)
        gate.set()
        return LLMAuthError(status_code=401)

    two = settings.model_copy(update={"scan_ai_concurrency": 2})
    client = FakeClient(responder)
    cands = [_candidate("a.py", VULN), _candidate("b.py", VULN), _candidate("c.py", VULN)]
    result = _run(two, cands, client)
    assert result.summary.status == AiStatus.AUTH_FAILED
    assert "c.py" not in client.paths
    assert result.hint_fingerprints == frozenset()
    expected: set[str] = set()
    for c in cands:
        expected |= _regex_fps(c)
    assert _fps(result.findings) == expected
    assert all(f.scanner == SCANNER_NAME for f in result.findings)


def test_transient_error_on_one_file_is_partial(settings: Settings) -> None:
    def responder(path: str) -> str | Exception:
        if path == "bad.py":
            return LLMTransientError(status_code=503)
        return _confirm_all(path)

    client = FakeClient(responder)
    bad = _candidate("bad.py", VULN)
    good = _candidate("good.py", VULN)
    result = _run(settings, [bad, good], client)
    assert result.summary.status == AiStatus.PARTIAL
    assert result.summary.files_failed == 1
    assert result.summary.files_analyzed == 1
    assert [(e.path, e.code) for e in result.file_errors] == [("bad.py", "ai_error")]
    bad_findings = [f for f in result.findings if f.file_path == "bad.py"]
    assert _fps(tuple(bad_findings)) == _regex_fps(bad)
    assert all(f.scanner == SCANNER_NAME for f in bad_findings)
    good_findings = [f for f in result.findings if f.file_path == "good.py"]
    assert [f.scanner for f in good_findings] == [LLM_SCANNER_NAME]
    assert result.hint_fingerprints == frozenset(_regex_fps(good))


def test_unanswered_hint_keeps_regex_finding(settings: Settings) -> None:
    client = FakeClient(_empty)
    cand = _candidate("a.py", VULN)
    result = _run(settings, [cand], client)
    assert _fps(result.findings) == _regex_fps(cand)
    assert result.summary.hints_unanswered == 1
    assert result.hint_fingerprints == frozenset()


def test_rejected_hint_keeps_regex_finding_with_triage_note(settings: Settings) -> None:
    """Review CR-03: an injected "false positive" verdict can never remove a regex finding."""
    client = FakeClient(
        lambda _p: json.dumps(
            {
                "findings": [],
                "hint_verdicts": [
                    {"hint_id": "h1", "verdict": "rejected", "reason": "parameterized upstream"}
                ],
            }
        )
    )
    cand = _candidate("a.py", VULN)
    result = _run(settings, [cand], client)
    assert _fps(result.findings) == _regex_fps(cand)  # same fingerprint, still observed
    (finding,) = result.findings
    assert finding.scanner == SCANNER_NAME
    assert finding.severity == cand.sast_findings[0].severity
    assert finding.description.startswith(cand.sast_findings[0].description)
    assert finding.description.endswith(f"{AI_TRIAGE_NOTE} — parameterized upstream")
    assert result.summary.hints_rejected == 1
    # Not protected: reconcile treats it as observed (new / reopened / last_seen updated).
    assert result.hint_fingerprints == frozenset()


def test_confirmed_hint_on_ignored_finding_creates_no_llm_finding(settings: Settings) -> None:
    client = FakeClient(_confirm_all)
    cand = _candidate("a.py", VULN)
    result = _run(settings, [cand], client, ignored=frozenset(_regex_fps(cand)))
    assert result.findings == ()
    assert result.hint_fingerprints == frozenset(_regex_fps(cand))


def test_shutdown_propagates(settings: Settings) -> None:
    client = FakeClient(_empty)
    with pytest.raises(ScanAborted) as info:
        _run(settings, [_candidate("a.py", VULN)], client, deadline=_deadline(stop=lambda: True))
    assert info.value.reason == "shutdown"
    assert client.closed


def test_low_deadline_skips_remaining_files_and_keeps_regex(settings: Settings) -> None:
    client = FakeClient(_confirm_all)
    cands = [_candidate("a.py", VULN), _candidate("b.py", VULN)]
    # 20 s left is inside the 30 s persistence reserve: the AI budget is empty.
    result = _run(settings, cands, client, deadline=_deadline(seconds=20.0))
    assert client.paths == []
    assert result.summary.status == AiStatus.NONE_ANALYZED
    assert AI_NOTICES[AiStatus.NONE_ANALYZED] in result.summary.notices
    assert result.summary.files_skipped == 2
    assert "AI analysis skipped 2 files (scan time budget)" in result.summary.notices
    assert result.file_errors == ()
    assert _fps(result.findings) == _regex_fps(cands[0]) | _regex_fps(cands[1])
    assert result.hint_fingerprints == frozenset()


# --- Review fixes: CR-02 time budget, WR-01 unexpected errors, WR-02 abort, WR-03 statuses ---


class FakeClock:
    def __init__(self) -> None:
        self.now = 5000.0
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


class SlowClient(FakeClient):
    """Each call costs ``cost`` fake seconds and honours the budget like the real client."""

    def __init__(self, clock: FakeClock, cost: float) -> None:
        super().__init__(_confirm_all)
        self._clock = clock
        self._cost = cost
        self.budgets: list[CallBudget] = []

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.budgets.append(budget)
        budget.check()
        self._clock.advance(self._cost)
        return super().complete_json(system=system, user=user, budget=budget)


def test_slow_provider_never_times_out_the_scan_and_keeps_regex(settings: Settings) -> None:
    """Review CR-02: a slow provider degrades AI coverage, it never fails deterministic scanning."""
    one = settings.model_copy(update={"scan_ai_concurrency": 1})
    clock = FakeClock()
    client = SlowClient(clock, cost=100.0)
    cands = [_candidate(f"v{i}.py", VULN) for i in range(6)]
    # 300 s scan budget - 30 s persistence reserve = 270 s for AI: three 100 s files start.
    deadline = Deadline(clock.now + 300.0, lambda: False, clock)
    result = _run(one, cands, client, deadline=deadline)
    assert len(client.paths) == 3
    assert result.summary.files_analyzed == 3
    assert result.summary.status == AiStatus.PARTIAL
    assert result.summary.files_skipped == 3
    assert "AI analysis skipped 3 files (scan time budget)" in result.summary.notices
    assert result.file_errors == ()
    for cand in cands[3:]:  # not analyzed: regex findings kept, nothing protected
        assert _regex_fps(cand) <= _fps(result.findings)
        assert not (_regex_fps(cand) & result.hint_fingerprints)
    # Every call ran against the AI budget, which ends before the scan deadline.
    assert all(b.deadline == deadline.monotonic_deadline - 30.0 for b in client.budgets)
    assert client.closed


def test_ai_budget_exhaustion_inside_a_call_is_a_skip_not_an_error(settings: Settings) -> None:
    clock = FakeClock()

    class ExhaustingClient(FakeClient):
        def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
            clock.advance(budget.remaining() + 1.0)
            budget.check()  # raises LLMBudgetExhaustedError
            return _empty("")

    one = settings.model_copy(update={"scan_ai_concurrency": 1})
    client = ExhaustingClient(_empty)
    cands = [_candidate("a.py", VULN), _candidate("b.py", VULN)]
    result = _run(one, cands, client, deadline=Deadline(clock.now + 600.0, lambda: False, clock))
    assert result.summary.status == AiStatus.NONE_ANALYZED
    assert result.summary.files_skipped == 2
    assert result.file_errors == ()
    assert _fps(result.findings) == _regex_fps(cands[0]) | _regex_fps(cands[1])


def test_unexpected_exception_is_a_per_file_ai_error(settings: Settings) -> None:
    """Review WR-01: a non-LLMError in a worker thread must not fail the scan."""

    def responder(path: str) -> str | Exception:
        if path == "bad.py":
            return RuntimeError("Cannot send a request, as the client has been closed.")
        return _confirm_all(path)

    client = FakeClient(responder)
    bad = _candidate("bad.py", VULN)
    good = _candidate("good.py", VULN)
    result = _run(settings, [bad, good], client)
    assert result.summary.status == AiStatus.PARTIAL
    assert [(e.path, e.code) for e in result.file_errors] == [("bad.py", "ai_error")]
    assert _regex_fps(bad) <= _fps(result.findings)


def test_shutdown_stops_in_flight_requests_and_submits_nothing_more(settings: Settings) -> None:
    """Review WR-02: cancel/lease loss/stop sets the stop event; in-flight calls end promptly."""
    stop_scan = threading.Event()
    entered = threading.Event()

    class BlockingClient(FakeClient):
        def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
            with self._lock:
                self.paths.append(prompt_path(user))
            entered.set()
            assert budget.stop is not None
            budget.stop.wait(30)  # the real client waits on this event instead of sleeping
            budget.check()  # raises LLMCancelledError once stopped
            return _empty("")

    two = settings.model_copy(update={"scan_ai_concurrency": 2})
    client = BlockingClient(_empty)
    cands = [_candidate(f"f{i}.py", VULN) for i in range(5)]

    def trigger() -> None:
        entered.wait(5)
        stop_scan.set()

    threading.Thread(target=trigger, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(ScanAborted) as info:
        _run(two, cands, client, deadline=_deadline(stop=stop_scan.is_set))
    assert info.value.reason == "shutdown"
    assert time.monotonic() - started < 10.0
    assert len(client.paths) <= 2  # only the first in-flight pair was ever sent
    assert client.closed


def test_all_files_failing_is_none_analyzed_not_partial(settings: Settings) -> None:
    """Review WR-03: zero files analyzed with candidates present is a degraded status."""
    client = FakeClient(lambda _p: LLMRequestError(status_code=404))
    cands = [_candidate("a.py", VULN), _candidate("b.py", CLEAN)]
    result = _run(settings, cands, client)
    assert result.summary.status == AiStatus.NONE_ANALYZED
    assert result.summary.files_analyzed == 0
    assert result.summary.files_failed == 2
    assert AI_NOTICES[AiStatus.NONE_ANALYZED] in result.summary.notices
    assert any("HTTP 404" in notice for notice in result.summary.notices)


def test_http_400_failure_surfaces_actionable_notice(settings: Settings) -> None:
    client = FakeClient(lambda _p: LLMRequestError(status_code=400))
    result = _run(settings, [_candidate("a.py", VULN)], client)
    assert result.summary.status == AiStatus.NONE_ANALYZED
    assert any("HTTP 400" in notice and "model name" in notice for notice in result.summary.notices)


def test_client_build_failure_is_config_invalid(settings: Settings) -> None:
    def broken(runtime: AiProviderRuntime, s: Settings) -> LLMClient:
        raise LLMRequestError()

    cands = [_candidate("a.py", VULN)]
    result = run_ai_stage(
        resolution=RUNTIME,
        candidates=cands,
        skipped_over_char_cap=0,
        repository_id=REPO_ID,
        secret_rules=SECRET_RULES,
        min_severity="info",
        settings=settings,
        deadline=_deadline(),
        client_factory=broken,
    )
    assert result.summary.status == AiStatus.CONFIG_INVALID
    assert result.summary.notices == (AI_NOTICES[AiStatus.CONFIG_INVALID],)
    assert result.file_errors == ()
    assert _fps(result.findings) == _regex_fps(cands[0])
    assert result.hint_fingerprints == frozenset()


def test_nothing_to_analyze_is_ran_with_notice(settings: Settings) -> None:
    result = _run(settings, [], FakeClient(_empty))
    assert result.summary.status == AiStatus.RAN
    assert result.summary.notices == ("No files were eligible for AI analysis.",)


def test_only_char_capped_files_is_none_analyzed(settings: Settings) -> None:
    result = _run(settings, [], FakeClient(_empty), skipped_over_char_cap=2)
    assert result.summary.status == AiStatus.NONE_ANALYZED
