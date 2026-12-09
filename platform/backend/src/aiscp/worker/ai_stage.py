"""Per-scan AI stage of the hybrid scanner (quick task 261209-0o7, ADR 0007). DB-free.

SINGLE INVARIANT (enforced only in ``_merge``): every candidate file that was NOT analyzed
successfully by the LLM keeps its regex SAST findings in the output and contributes nothing to
``hint_fingerprints``. That covers files skipped by the per-scan cap, the character cap or the
time budget; the file whose call raised ``LLMAuthError``; every file queued, in flight or never
submitted after that auth event (in-flight successes that arrive after the event are discarded);
any other ``LLMError``; and any unexpected exception in an analyzer thread (review WR-01).

LLM output can only add or confirm findings (review CR-03). It never changes scan state or
finding status and never removes a deterministic finding:

* a "rejected" hint keeps its regex finding (scanner ``aiscp-pattern-rules``, same fingerprint),
  with a bounded "AI triage: likely false positive" note appended to its description;
* a "confirmed" hint is replaced by an ``aiscp-llm`` finding with at least the regex severity, and
  only then is the regex fingerprint protected from FIXED in reconcile (``hint_fingerprints``);
* a confirmed hint whose regex finding is IGNORED creates no aiscp-llm finding.

Time (review CR-02, WR-02): the stage has its own budget, the scan deadline minus
``AI_PERSIST_RESERVE_SECONDS``. It never raises the scan timeout; when the budget runs out it stops
submitting, abandons in-flight requests (their files count as skipped and keep regex findings)
and returns. Cancellation, lease loss and worker shutdown set a stop event that short-circuits
retries and backoff in the client, then the stage raises ``ScanAborted("shutdown")``.
"""

from __future__ import annotations

import dataclasses
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Final, Literal

from aiscp.ai.analyzer import FileAnalysis, FileAnalyzer
from aiscp.ai.client import (
    CallBudget,
    LLMAuthError,
    LLMBudgetExhaustedError,
    LLMCancelledError,
    LLMClient,
    LLMError,
)
from aiscp.ai.prompt import PROMPT_VERSION
from aiscp.ai.types import (
    AI_NOTICES,
    AiProviderRuntime,
    AiResolution,
    AiScanSummary,
    AiStatus,
    AiUnavailable,
)
from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import (
    FILE_ERROR_MESSAGES,
    Deadline,
    FileError,
    RawMatch,
    Rule,
    ScanAborted,
    SeverityName,
)

_log = get_logger(__name__)

AI_SOURCE_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".go", ".rb",
        ".php", ".cs", ".c", ".h", ".cpp", ".hpp", ".rs", ".swift", ".scala", ".sh", ".sql",
        ".yaml", ".yml", ".tf", ".html", ".vue",
    }
)  # fmt: skip

# Time kept free after the AI stage so the scan can be finalized and persisted before its deadline.
AI_PERSIST_RESERVE_SECONDS: Final = 30.0
# A file is not submitted with less AI budget than this left.
MIN_FILE_BUDGET_SECONDS: Final = 5.0
# How long an abort or budget stop waits for in-flight threads before closing the client.
JOIN_GRACE_SECONDS: Final = 5.0
_WAIT_POLL_SECONDS: Final = 1.0

AI_TRIAGE_NOTE: Final = "AI triage: likely false positive"

ClientFactory = Callable[[AiProviderRuntime, Settings], LLMClient]


@dataclass(frozen=True, slots=True)
class AiCandidate:
    """A decoded file eligible for AI analysis. ``sast_findings[i]`` is ``sast_hits[i]``."""

    path: str
    text: str
    sast_hits: tuple[RawMatch, ...]
    sast_findings: tuple[NormalizedFinding, ...]


@dataclass(frozen=True, slots=True)
class AiStageResult:
    findings: tuple[NormalizedFinding, ...]
    file_errors: tuple[FileError, ...]
    hint_fingerprints: frozenset[str]
    summary: AiScanSummary


@dataclass(frozen=True, slots=True)
class _AuthStopped:
    """Marker: the file was not analyzed because the provider rejected the key."""


_AUTH_STOPPED: Final = _AuthStopped()


@dataclass(frozen=True, slots=True)
class _FileFailed:
    """Marker: the file was not analyzed. ``skipped`` = time budget/stop, ``error`` = ai_error."""

    kind: Literal["error", "skipped"]
    error_class: str
    status_code: int | None = None


_Outcome = FileAnalysis | _AuthStopped | _FileFailed


def _describe_ai_failure(error_class: str, status_code: int | None) -> str:
    """Bounded, fixed-text summary of why a provider call failed (never contains bodies/keys)."""
    if status_code == 400:
        return "Provider rejected request (HTTP 400 — check the model name and settings)."
    if status_code == 404:
        return "Provider returned HTTP 404 (check the model name and base URL in Settings)."
    if status_code == 429:
        return "Provider rate limit or quota exceeded (HTTP 429)."
    if status_code is not None and status_code >= 500:
        return f"Provider server error (HTTP {status_code})."
    if status_code is not None:
        return f"Provider returned HTTP {status_code}."
    if error_class == "LLMMalformedResponseError":
        return "Provider returned malformed JSON."
    if error_class == "LLMTransientError":
        return "Provider timed out or was temporarily unavailable."
    if error_class == "LLMRequestError":
        return "Provider request or resolved host was refused."
    return f"Unexpected analyzer error ({error_class})."


def _hint_id(index: int) -> str:
    return f"h{index + 1}"


@dataclass(slots=True)
class _Counters:
    files_analyzed: int = 0
    findings_reported: int = 0
    findings_rejected: int = 0
    hints_confirmed: int = 0
    hints_rejected: int = 0
    hints_unanswered: int = 0


def _with_triage_note(finding: NormalizedFinding, reason: str) -> NormalizedFinding:
    """Annotate a regex finding the LLM called a false positive. The fingerprint is unchanged."""
    note = f"{AI_TRIAGE_NOTE} — {reason}" if reason else AI_TRIAGE_NOTE
    description = f"{finding.description}\n\n{note}" if finding.description else note
    return dataclasses.replace(finding, description=description)


def _merge(
    candidates: Sequence[AiCandidate],
    analyses: Mapping[str, FileAnalysis],
    ignored_fingerprints: frozenset[str],
) -> tuple[list[NormalizedFinding], frozenset[str], _Counters]:
    """The only place that combines regex and LLM results (see module invariant)."""
    findings: list[NormalizedFinding] = []
    protected: set[str] = set()
    counters = _Counters()
    for cand in sorted(candidates, key=lambda c: c.path):
        analysis = analyses.get(cand.path)
        if analysis is None:
            findings.extend(cand.sast_findings)
            continue
        counters.files_analyzed += 1
        counters.findings_reported += analysis.findings_reported
        counters.findings_rejected += analysis.findings_rejected
        counters.hints_confirmed += len(analysis.confirmed_hint_ids)
        counters.hints_rejected += len(analysis.rejected_hint_ids)
        counters.hints_unanswered += len(analysis.unanswered_hint_ids)

        suppressed: set[str] = set()
        for index, regex_finding in enumerate(cand.sast_findings):
            hint_id = _hint_id(index)
            if hint_id in analysis.rejected_hint_ids:
                # Observed regex finding, annotated only: never suppressed, never protected.
                reason = analysis.rejected_hint_reasons.get(hint_id, "")
                findings.append(_with_triage_note(regex_finding, reason))
                continue
            if hint_id not in analysis.confirmed_hint_ids:
                findings.append(regex_finding)
                continue
            protected.add(regex_finding.fingerprint)
            if regex_finding.fingerprint in ignored_fingerprints:
                llm_fp = analysis.hint_finding_fps.get(hint_id)
                if llm_fp is not None:
                    suppressed.add(llm_fp)
        findings.extend(f for f in analysis.findings if f.fingerprint not in suppressed)
    return findings, frozenset(protected), counters


def run_ai_stage(
    *,
    resolution: AiResolution,
    candidates: Sequence[AiCandidate],
    skipped_over_char_cap: int,
    repository_id: uuid.UUID,
    secret_rules: Sequence[Rule],
    min_severity: SeverityName,
    settings: Settings,
    deadline: Deadline,
    client_factory: ClientFactory,
    ignored_fingerprints: frozenset[str] = frozenset(),
    skipped_over_cap: int = 0,
) -> AiStageResult:
    """Analyze ``candidates`` with the configured LLM. Raises ``ScanAborted`` only on shutdown.

    ``skipped_over_cap`` counts candidates the pipeline already dropped (memory bound) because
    they exceed the per-scan file cap; their regex findings were kept by the caller.
    """
    if isinstance(resolution, AiUnavailable):
        findings, _, _ = _merge(candidates, {}, ignored_fingerprints)
        return AiStageResult(
            findings=tuple(findings),
            file_errors=(),
            hint_fingerprints=frozenset(),
            summary=AiScanSummary.not_run(resolution.status),
        )

    try:
        client = client_factory(resolution, settings)
    except LLMError as exc:
        _log.warning(
            "scan.ai.client_unavailable",
            provider=resolution.provider,
            error_class=type(exc).__name__,
        )
        findings, _, _ = _merge(candidates, {}, ignored_fingerprints)
        return AiStageResult(
            findings=tuple(findings),
            file_errors=(),
            hint_fingerprints=frozenset(),
            summary=AiScanSummary(
                status=AiStatus.CONFIG_INVALID,
                provider=resolution.provider,
                model=resolution.model,
                prompt_version=PROMPT_VERSION,
                notices=(AI_NOTICES[AiStatus.CONFIG_INVALID],),
            ),
        )

    ordered = sorted(candidates, key=lambda c: (0 if c.sast_hits else 1, c.path))
    max_files = settings.scan_ai_max_files
    selected = ordered[:max_files]
    cap_skipped = len(ordered) - len(selected) + skipped_over_cap

    analyses: dict[str, FileAnalysis] = {}
    failed: list[str] = []
    failure_reasons: list[tuple[str, int | None]] = []
    auth_event = threading.Event()
    try:
        budget_skipped = _analyze_all(
            client=client,
            selected=selected,
            repository_id=repository_id,
            secret_rules=secret_rules,
            min_severity=min_severity,
            settings=settings,
            deadline=deadline,
            auth_event=auth_event,
            analyses=analyses,
            failed=failed,
            failure_reasons=failure_reasons,
        )
    finally:
        client.close()

    findings, protected, counters = _merge(candidates, analyses, ignored_fingerprints)
    file_errors = tuple(
        FileError(path=path, code="ai_error", message=FILE_ERROR_MESSAGES["ai_error"])
        for path in sorted(failed)
    )

    had_work = bool(candidates) or skipped_over_char_cap > 0 or skipped_over_cap > 0
    notices: list[str] = []
    if auth_event.is_set():
        status = AiStatus.AUTH_FAILED
        notices.append(AI_NOTICES[AiStatus.AUTH_FAILED])
    elif had_work and counters.files_analyzed == 0:
        status = AiStatus.NONE_ANALYZED
        notices.append(AI_NOTICES[AiStatus.NONE_ANALYZED])
    elif failed or cap_skipped or skipped_over_char_cap or budget_skipped:
        status = AiStatus.PARTIAL
    else:
        status = AiStatus.RAN
        if not had_work:
            notices.append("No files were eligible for AI analysis.")
    if cap_skipped:
        notices.append(f"AI analysis skipped {cap_skipped} files (per-scan limit {max_files})")
    if skipped_over_char_cap:
        notices.append(
            f"AI analysis skipped {skipped_over_char_cap} files larger than "
            f"{settings.scan_ai_max_file_chars} characters"
        )
    if budget_skipped:
        notices.append(f"AI analysis skipped {budget_skipped} files (scan time budget)")
    if failed and not auth_event.is_set():
        reason_suffix = f" ({_describe_ai_failure(*failure_reasons[0])})" if failure_reasons else ""
        notices.append(
            f"AI analysis failed for {len(failed)} files; regex rule results were kept for them"
            f"{reason_suffix}"
        )

    summary = AiScanSummary(
        status=status,
        provider=resolution.provider,
        model=resolution.model,
        prompt_version=PROMPT_VERSION,
        files_analyzed=counters.files_analyzed,
        files_skipped=cap_skipped + skipped_over_char_cap + budget_skipped,
        files_failed=len(failed),
        findings_reported=counters.findings_reported,
        findings_rejected=counters.findings_rejected,
        hints_confirmed=counters.hints_confirmed,
        hints_rejected=counters.hints_rejected,
        hints_unanswered=counters.hints_unanswered,
        notices=tuple(notices),
    )
    return AiStageResult(
        findings=tuple(findings),
        file_errors=file_errors,
        hint_fingerprints=protected,
        summary=summary,
    )


def _join_bounded(futures: Iterable[Future[_Outcome]]) -> None:
    pending = list(futures)
    if pending:
        wait(pending, timeout=JOIN_GRACE_SECONDS)


def _analyze_all(
    *,
    client: LLMClient,
    selected: Sequence[AiCandidate],
    repository_id: uuid.UUID,
    secret_rules: Sequence[Rule],
    min_severity: SeverityName,
    settings: Settings,
    deadline: Deadline,
    auth_event: threading.Event,
    analyses: dict[str, FileAnalysis],
    failed: list[str],
    failure_reasons: list[tuple[str, int | None]] | None = None,
) -> int:
    """Run analyses with bounded concurrency; fill ``analyses``/``failed``, return budget skips."""
    analyzer = FileAnalyzer(client, secret_rules=secret_rules, min_severity=min_severity)
    concurrency = settings.scan_ai_concurrency
    clock = deadline.clock
    ai_deadline = deadline.monotonic_deadline - AI_PERSIST_RESERVE_SECONDS
    stop = threading.Event()
    budget = CallBudget(
        request_timeout=float(settings.scan_ai_request_timeout_seconds),
        deadline=ai_deadline,
        clock=clock,
        stop=stop,
    )

    def analyze_one(cand: AiCandidate) -> _Outcome:
        if auth_event.is_set():
            return _AUTH_STOPPED
        if stop.is_set():
            return _FileFailed(kind="skipped", error_class="LLMCancelledError")
        hints = [(_hint_id(i), hit) for i, hit in enumerate(cand.sast_hits)]
        try:
            return analyzer.analyze(repository_id, cand.path, cand.text, hints, budget=budget)
        except LLMAuthError:
            auth_event.set()
            stop.set()
            return _AUTH_STOPPED
        except (LLMBudgetExhaustedError, LLMCancelledError) as exc:
            return _FileFailed(kind="skipped", error_class=type(exc).__name__)
        except LLMError as exc:
            return _FileFailed(
                kind="error", error_class=type(exc).__name__, status_code=exc.status_code
            )
        except Exception as exc:
            # Per-file isolation (WR-01): an unexpected error (httpx edge case, closed client,
            # analyzer bug) becomes this file's ai_error instead of failing the whole scan. Only
            # the class name is logged; the message could carry provider or repository text.
            _log.warning("scan.ai.file_unexpected_error", error_class=type(exc).__name__)
            return _FileFailed(kind="error", error_class=type(exc).__name__)

    executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="aiscp-ai")
    in_flight: dict[Future[_Outcome], AiCandidate] = {}
    abandoned: list[Future[_Outcome]] = []
    queue = list(selected)
    next_index = 0
    budget_skipped = 0
    stop_submitting = False
    try:
        while True:
            if deadline.should_stop():
                raise ScanAborted("shutdown")
            if auth_event.is_set():
                stop_submitting = True
            ai_left = ai_deadline - clock()
            if ai_left < MIN_FILE_BUDGET_SECONDS:
                stop_submitting = True
            while not stop_submitting and next_index < len(queue) and len(in_flight) < concurrency:
                cand = queue[next_index]
                next_index += 1
                in_flight[executor.submit(analyze_one, cand)] = cand
            if not in_flight:
                break
            if ai_left <= 0:
                # Budget over: abandon in-flight requests; their files keep regex findings.
                stop.set()
                abandoned = list(in_flight)
                if auth_event.is_set():
                    failed.extend(c.path for c in in_flight.values())
                else:
                    budget_skipped += len(in_flight)
                in_flight.clear()
                break
            done, _ = wait(
                in_flight, timeout=min(_WAIT_POLL_SECONDS, ai_left), return_when=FIRST_COMPLETED
            )
            for fut in done:
                cand = in_flight.pop(fut)
                result = fut.result()
                if isinstance(result, _AuthStopped) or auth_event.is_set():
                    failed.append(cand.path)
                    continue
                if isinstance(result, _FileFailed):
                    if result.kind == "skipped":
                        budget_skipped += 1
                        continue
                    _log.warning(
                        "scan.ai.file_failed",
                        error_class=result.error_class,
                        status_code=result.status_code,
                    )
                    if failure_reasons is not None:
                        failure_reasons.append((result.error_class, result.status_code))
                    failed.append(cand.path)
                    continue
                analyses[cand.path] = result
    except BaseException:
        stop.set()
        executor.shutdown(wait=False, cancel_futures=True)
        _join_bounded(in_flight)
        raise
    stop.set()
    executor.shutdown(wait=False, cancel_futures=True)
    _join_bounded(abandoned)
    not_submitted = [c.path for c in queue[next_index:]]
    if auth_event.is_set():
        # Every selected file not yet analyzed is an ai_error under the single auth notice.
        failed.extend(not_submitted)
    else:
        budget_skipped += len(not_submitted)
    return budget_skipped
