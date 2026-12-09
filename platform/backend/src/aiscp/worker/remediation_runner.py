"""Remediation worker: turns one queued attempt into proposed, rejected or failed.

Execution model (Phase 4): the model's reply is untrusted. It only ever yields a *proposal* that
deterministic code classifies; nothing here lets model text choose a state. The pipeline is a pure
composition of the remediation modules:

    blob read at the finding commit (git objects only) -> path pre-flight -> decode -> redacted
    window -> one LLM call within a ``CallBudget`` -> strict parse -> patch guards -> platform
    diff -> static re-scan

Repository content is never executed: the only repository access is a single git object read and
in-process regex matching. Every failure maps to a fixed reason code; exception text is never
stored or logged (only ``error_class``). The decrypted provider key stays inside the resolved
runtime and the LLM client.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from pydantic import SecretStr
from sqlalchemy.orm import Session

from aiscp.ai.client import (
    CallBudget,
    LLMBudgetExhaustedError,
    LLMCancelledError,
    LLMError,
    LLMMalformedResponseError,
    LLMTransientError,
    build_llm_client,
)
from aiscp.ai.redact import clean_model_text, redacted_fragments
from aiscp.ai.resolve import resolve_ai_runtime
from aiscp.ai.types import AiProviderRuntime, AiUnavailable
from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.crypto import UndecryptableError
from aiscp.core.errors import NotFoundError
from aiscp.core.logging import get_logger
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.gitsource.runner import GitRunner
from aiscp.gitsource.source import CloneSource, InvalidTokenError
from aiscp.providers.base import InvalidCloneUrlError
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.codes import RemediationReasonCode
from aiscp.remediation.diff import DiffEmpty, DiffTooLarge, build_unified_diff, diff_sha256
from aiscp.remediation.guards import (
    GuardLimits,
    GuardRejected,
    apply_and_guard,
    check_target_path,
    decode_original,
)
from aiscp.remediation.lifecycle import RemediationLifecycle
from aiscp.remediation.models import Remediation
from aiscp.remediation.prompt import REMEDIATION_PROMPT_VERSION, build_remediation_prompt
from aiscp.remediation.proposal import ProposalInvalid, parse_proposal
from aiscp.remediation.rescan import static_rescan
from aiscp.remediation.source import SourceTooLarge, SourceUnavailable, read_finding_blob
from aiscp.remediation.window import WindowError, build_window
from aiscp.repositories.models import Repository
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline
from aiscp.settings.models import CredentialKind
from aiscp.settings.service import CredentialService
from aiscp.worker.ai_stage import ClientFactory
from aiscp.worker.auto_publish import auto_accept_and_publish, sweep_auto_publish
from aiscp.worker.remediation_queue import ClaimedRemediation, RemediationQueue
from aiscp.worker.sources import PipelineFailure, RepositoryRef, clone_source_for

_log = get_logger(__name__)

Code = RemediationReasonCode

_SENTINEL_ACTOR_ID: Final = uuid.UUID(int=0)
# Seconds of the job timeout kept back for the re-scan and the fenced finalize.
_JOB_SLACK_SECONDS: Final = 30
# Upper bound for the in-process static re-scan of one file.
_RESCAN_SECONDS: Final = 10.0
_EXPLANATION_LIMIT: Final = 8000
_NOTES_LIMIT: Final = 2000

_WINDOW_ERROR_CODES: Final[dict[str, RemediationReasonCode]] = {
    "finding_line_out_of_range": Code.APPLY_MISMATCH,
    "finding_span_too_large": Code.SIZE_LIMIT,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _default_provenance_label(runtime: AiProviderRuntime) -> tuple[str, str]:
    return runtime.provider, runtime.model


# -- pipeline outcome ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Provenance:
    """Facts known so far about an attempt; LLM fields are set only once the model is called."""

    blob_sha: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    window_start: int | None = None
    window_end: int | None = None


@dataclass(frozen=True, slots=True)
class _Proposed:
    edit_start: int
    edit_end: int
    diff: str
    diff_sha256: str
    explanation: str
    model_confidence: str | None
    model_notes: str | None
    checks: dict[str, Any] = field(repr=False)


@dataclass(frozen=True, slots=True)
class _Rejected:
    code: RemediationReasonCode


@dataclass(frozen=True, slots=True)
class _Failed:
    code: RemediationReasonCode


@dataclass(frozen=True, slots=True)
class _Release:
    """The worker is stopping: hand the attempt back to the queue without a terminal state."""


_Outcome = _Proposed | _Rejected | _Failed | _Release


@dataclass(frozen=True, slots=True)
class _Inputs:
    repo: RepositoryRef
    commit_sha: str
    file_path: str
    finding_line: int
    finding_end_line: int | None
    rule_id: str
    rule_name: str
    category: str
    cwe: str | None
    severity: str
    scanner: str
    description: str
    remediation_hint: str


class _SourceFailure(Exception):
    """The repository source could not be resolved (mapped to ``source_unavailable``)."""


class RemediationWorker:
    """Claims queued remediation attempts and runs the deterministic remediation pipeline."""

    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], Session],
        *,
        worker_id: str,
        stop_event: threading.Event,
        llm_client_factory: ClientFactory = build_llm_client,
        provenance_label: Callable[
            [AiProviderRuntime], tuple[str, str]
        ] = _default_provenance_label,
        runner_factory: Callable[..., GitRunner] = GitRunner,
        clock: Callable[[], datetime] = _utcnow,
        monotonic_clock: Callable[[], float] = time.monotonic,
        pull_client_factory: Callable[[], GitHubPullClient] = GitHubPullClient,
    ) -> None:
        self._settings = settings
        self._pull_client_factory = pull_client_factory
        self._session_factory = session_factory
        self._worker_id = worker_id
        self._stop_event = stop_event
        self._llm_client_factory = llm_client_factory
        self._provenance_label = provenance_label
        self._runner_factory = runner_factory
        self._clock = clock
        self._mono_clock = monotonic_clock
        self._queue = RemediationQueue(session_factory, settings, worker_id, clock=clock)

    # -- loop -----------------------------------------------------------------------------------

    def run_once(self) -> bool:
        """Recover leases and process at most one attempt; True if one was claimed."""
        self._queue.recover_expired()
        claimed = self._queue.claim()
        if claimed is None:
            return False

        lease_lost = False
        done_event = threading.Event()
        wake_seconds = min(max(0.05, self._settings.remediation_lease_seconds / 3.0), 5.0)

        def _heartbeat_loop() -> None:
            nonlocal lease_lost
            while not done_event.wait(wake_seconds):
                if self._stop_event.is_set():
                    break
                try:
                    if not self._queue.heartbeat(claimed):
                        lease_lost = True
                        break
                except Exception as exc:
                    _log.warning(
                        "remediation.heartbeat.error",
                        remediation_id=str(claimed.remediation_id),
                        error_class=type(exc).__name__,
                    )

        hb_thread = threading.Thread(
            target=_heartbeat_loop,
            name=f"aiscp-rem-hb-{claimed.remediation_id}",
            daemon=True,
        )
        hb_thread.start()

        provenance = _Provenance()
        outcome: _Outcome
        try:
            outcome = self._process(claimed, provenance, lambda: lease_lost)
        except Exception as exc:
            # The only broad handler: the attempt is visibly failed with a fixed code, and only
            # the exception class is logged (its message may carry repository or model text).
            _log.warning(
                "remediation.worker.unexpected_error",
                remediation_id=str(claimed.remediation_id),
                error_class=type(exc).__name__,
            )
            outcome = _Failed(Code.INTERNAL_ERROR)
        finally:
            done_event.set()
            hb_thread.join(timeout=5.0)

        if lease_lost:
            self._log_lease_lost(claimed)
            return True
        if isinstance(outcome, _Release):
            self._queue.release(claimed)
            return True
        self._finalize(claimed, outcome, provenance)
        if isinstance(outcome, _Proposed):
            self._auto_publish(claimed)
        return True

    def _auto_publish(self, claimed: ClaimedRemediation) -> None:
        """Auto-accept + publish, or replace a failed proposal; never fails the attempt."""
        try:
            auto_accept_and_publish(
                settings=self._settings,
                session_factory=self._session_factory,
                scope=self._scope(claimed),
                remediation_id=claimed.remediation_id,
                client_factory=self._pull_client_factory,
            )
        except Exception as exc:
            # The proposal is already stored; the operator can still accept and publish it.
            _log.warning(
                "remediation.auto_publish.unexpected_error",
                remediation_id=str(claimed.remediation_id),
                error_class=type(exc).__name__,
            )

    def run_forever(self) -> None:
        """Continuously recover and run queued attempts until ``stop_event`` is set.

        When idle, the auto-publish sweep (quick 261210-0z1) runs at most once per
        ``remediation_auto_publish_sweep_seconds``.
        """
        last_sweep = float("-inf")
        while not self._stop_event.is_set():
            processed = self.run_once()
            if processed:
                continue
            now = self._mono_clock()
            if now - last_sweep >= self._settings.remediation_auto_publish_sweep_seconds:
                last_sweep = now
                self.sweep_once()
            self._stop_event.wait(self._settings.worker_poll_interval_seconds)

    def sweep_once(self) -> None:
        """Publish fixes the inline auto-publish missed; never stops the worker loop."""
        try:
            sweep_auto_publish(
                settings=self._settings,
                session_factory=self._session_factory,
                client_factory=self._pull_client_factory,
                clock=self._clock,
            )
        except Exception as exc:
            _log.warning(
                "remediation.auto_publish.sweep_unexpected_error", error_class=type(exc).__name__
            )

    # -- inputs -----------------------------------------------------------------------------------

    def _load_inputs(
        self, claimed: ClaimedRemediation
    ) -> tuple[_Inputs, AiProviderRuntime | AiUnavailable] | None:
        """Snapshot the attempt, finding and repository, each re-checked against the tenant."""
        org_id = claimed.organization_id
        with self._session_factory() as session:
            remediation = session.get(Remediation, claimed.remediation_id)
            finding = session.get(Finding, claimed.finding_id)
            repo = session.get(Repository, claimed.repository_id)
            if (
                remediation is None
                or finding is None
                or repo is None
                or remediation.organization_id != org_id
                or finding.organization_id != org_id
                or repo.organization_id != org_id
                or remediation.finding_id != finding.id
                or remediation.repository_id != repo.id
                or finding.repository_id != repo.id
            ):
                return None
            inputs = _Inputs(
                repo=RepositoryRef(
                    organization_id=repo.organization_id,
                    repository_id=repo.id,
                    owner=repo.owner,
                    name=repo.name,
                    clone_url=repo.clone_url,
                    default_branch=repo.default_branch,
                    can_read=repo.can_read,
                    last_scanned_sha=repo.last_scanned_sha,
                ),
                # The attempt pins the commit and path recorded when it was requested.
                commit_sha=remediation.commit_sha,
                file_path=remediation.file_path,
                finding_line=finding.line,
                finding_end_line=finding.end_line,
                rule_id=finding.rule_id,
                rule_name=finding.rule_name,
                category=finding.category,
                cwe=finding.cwe,
                severity=finding.severity,
                scanner=finding.scanner,
                description=finding.description,
                remediation_hint=finding.remediation,
            )
            ai = resolve_ai_runtime(session, self._settings, self._scope(claimed))
            return inputs, ai

    def _scope(self, claimed: ClaimedRemediation) -> Scope:
        return Scope(
            organization_id=claimed.organization_id,
            user_id=claimed.requested_by or _SENTINEL_ACTOR_ID,
        )

    def _resolve_clone_source(
        self, claimed: ClaimedRemediation, repo: RepositoryRef
    ) -> CloneSource:
        scope = self._scope(claimed)

        def _load_token() -> SecretStr:
            with self._session_factory() as session:
                try:
                    return CredentialService(session, self._settings).reveal_for_internal_use(
                        scope, CredentialKind.GITHUB_PAT.value
                    )
                except (NotFoundError, UndecryptableError) as exc:
                    raise _SourceFailure from exc

        try:
            return clone_source_for(self._settings, repo, _load_token)
        except (PipelineFailure, InvalidTokenError, InvalidCloneUrlError, ValueError) as exc:
            raise _SourceFailure from exc

    # -- pipeline ---------------------------------------------------------------------------------

    def _process(
        self,
        claimed: ClaimedRemediation,
        provenance: _Provenance,
        lease_lost: Callable[[], bool],
    ) -> _Outcome:
        settings = self._settings
        loaded = self._load_inputs(claimed)
        if loaded is None:
            return _Failed(Code.INTERNAL_ERROR)
        inputs, ai = loaded
        if isinstance(ai, AiUnavailable):
            return _Failed(Code.AI_NOT_CONFIGURED)
        if not inputs.repo.can_read:
            return _Failed(Code.SOURCE_UNAVAILABLE)

        try:
            source = self._resolve_clone_source(claimed, inputs.repo)
        except _SourceFailure as exc:
            _log.info(
                "remediation.worker.source_unresolved",
                remediation_id=str(claimed.remediation_id),
                error_class=type(exc.__cause__).__name__,
            )
            return _Failed(Code.SOURCE_UNAVAILABLE)

        blob = read_finding_blob(
            settings=settings,
            source=source,
            commit_sha=inputs.commit_sha,
            file_path=inputs.file_path,
            max_bytes=settings.remediation_max_file_bytes,
            runner_factory=self._runner_factory,
        )
        if isinstance(blob, SourceUnavailable):
            return _Failed(Code.SOURCE_UNAVAILABLE)
        if isinstance(blob, SourceTooLarge):
            return _Rejected(Code.SIZE_LIMIT)
        provenance.blob_sha = blob.blob_sha

        # Pre-flight: unsafe or denied targets are rejected before any model call.
        path_rejection = check_target_path(
            inputs.file_path,
            tree_mode=blob.mode,
            object_type=blob.object_type,
            denied_globs=settings.remediation_denied_paths,
        )
        if path_rejection is not None:
            return _Rejected(path_rejection.code)

        original = decode_original(blob.data, max_file_bytes=settings.remediation_max_file_bytes)
        if isinstance(original, GuardRejected):
            return _Rejected(original.code)

        secret_rules = tuple(r for r in default_ruleset() if r.is_secret)
        try:
            window = build_window(
                original.text,
                finding_line=inputs.finding_line,
                finding_end_line=inputs.finding_end_line,
                context_lines=settings.remediation_context_lines,
                max_span_lines=settings.remediation_max_finding_span_lines,
                secret_rules=secret_rules,
            )
        except WindowError as exc:
            return _Rejected(_WINDOW_ERROR_CODES[exc.code])
        provenance.window_start = window.start_line
        provenance.window_end = window.end_line

        if self._stop_event.is_set():
            return _Release()

        system, user = build_remediation_prompt(
            file_path=inputs.file_path,
            window=window,
            rule_id=inputs.rule_id,
            rule_name=inputs.rule_name,
            category=inputs.category,
            cwe=inputs.cwe,
            severity=inputs.severity,
            description=inputs.description,
            remediation_hint=inputs.remediation_hint,
            nonce=secrets.token_hex(8),
        )
        provenance.provider, provenance.model = self._provenance_label(ai)
        provenance.prompt_version = REMEDIATION_PROMPT_VERSION

        raw_or_outcome = self._call_model(claimed, ai, system, user)
        if not isinstance(raw_or_outcome, str):
            return raw_or_outcome
        proposal = parse_proposal(raw_or_outcome)
        if isinstance(proposal, ProposalInvalid):
            return _Rejected(proposal.code)

        guarded = apply_and_guard(
            original=original,
            finding_path=inputs.file_path,
            finding_line=window.finding_line,
            finding_end_line=window.finding_end_line,
            window=window,
            proposal=proposal,
            limits=GuardLimits(
                max_changed_lines=settings.remediation_max_changed_lines,
                max_replacement_bytes=settings.remediation_max_replacement_bytes,
                max_file_bytes=settings.remediation_max_file_bytes,
            ),
        )
        if isinstance(guarded, GuardRejected):
            return _Rejected(guarded.code)

        try:
            diff = build_unified_diff(
                inputs.file_path,
                original.text,
                guarded.patched_text,
                max_bytes=settings.remediation_max_diff_bytes,
            )
        except DiffTooLarge:
            return _Rejected(Code.SIZE_LIMIT)
        except DiffEmpty:
            return _Rejected(Code.NO_OP)

        checks = static_rescan(
            finding_rule_id=inputs.rule_id,
            finding_scanner=inputs.scanner,
            finding_severity=inputs.severity,
            file_path=inputs.file_path,
            original_text=original.text,
            patched_text=guarded.patched_text,
            edit_start=guarded.edit_start,
            new_end_line=guarded.new_end_line,
            near_lines=settings.remediation_rescan_near_lines,
            threshold_severity=settings.remediation_new_finding_fail_severity,
            rules=default_ruleset(),
            deadline=Deadline(
                monotonic_deadline=self._mono_clock() + _RESCAN_SECONDS,
                should_stop=lambda: self._stop_event.is_set() or lease_lost(),
                clock=self._mono_clock,
            ),
        )
        # A re-scan cut short by shutdown reports failed checks; requeue instead of storing them.
        if self._stop_event.is_set():
            return _Release()

        fragments = redacted_fragments(original.text, secret_rules)
        notes = (
            None
            if proposal.notes is None
            else clean_model_text(proposal.notes, secret_rules, _NOTES_LIMIT, fragments)
        )
        return _Proposed(
            edit_start=guarded.edit_start,
            edit_end=guarded.edit_end,
            diff=diff,
            diff_sha256=diff_sha256(diff),
            explanation=clean_model_text(
                proposal.explanation, secret_rules, _EXPLANATION_LIMIT, fragments
            ),
            model_confidence=proposal.confidence,
            model_notes=notes or None,
            checks=checks,
        )

    def _provider_outcome(self, claimed: ClaimedRemediation, exc: LLMError) -> _Outcome:
        """Map a provider error class to a fixed outcome; never carry its text or status."""
        _log.info(
            "remediation.worker.provider_error",
            remediation_id=str(claimed.remediation_id),
            error_class=type(exc).__name__,
        )
        if isinstance(exc, LLMCancelledError) or self._stop_event.is_set():
            return _Release()
        if isinstance(exc, LLMTransientError | LLMBudgetExhaustedError):
            return _Failed(Code.PROVIDER_TIMEOUT)
        if isinstance(exc, LLMMalformedResponseError):
            return _Rejected(Code.SCHEMA_INVALID)
        return _Failed(Code.PROVIDER_ERROR)

    def _call_model(
        self, claimed: ClaimedRemediation, ai: AiProviderRuntime, system: str, user: str
    ) -> str | _Outcome:
        """Make exactly one model call; map every provider error class to a fixed outcome."""
        settings = self._settings
        budget = CallBudget.starting_now(
            float(settings.remediation_ai_request_timeout_seconds),
            float(settings.remediation_timeout_seconds - _JOB_SLACK_SECONDS),
            stop=self._stop_event,
        )
        try:
            # build_llm_client can itself raise LLMRequestError (unknown provider / unsafe URL).
            client = self._llm_client_factory(ai, settings)
        except LLMError as exc:
            return self._provider_outcome(claimed, exc)
        try:
            return client.complete_json(system=system, user=user, budget=budget)
        except LLMError as exc:
            return self._provider_outcome(claimed, exc)
        finally:
            client.close()

    # -- finalize ---------------------------------------------------------------------------------

    def _log_lease_lost(self, claimed: ClaimedRemediation) -> None:
        _log.warning(
            "remediation.worker.finalize.lease_lost",
            remediation_id=str(claimed.remediation_id),
            attempt=claimed.attempt,
        )

    def _finalize(
        self,
        claimed: ClaimedRemediation,
        outcome: _Proposed | _Rejected | _Failed,
        provenance: _Provenance,
    ) -> None:
        """Write the terminal state only while this lease still owns the attempt (fenced)."""
        with self._session_factory() as session:
            row = self._queue.is_owned(session, claimed)
            if row is None:
                self._log_lease_lost(claimed)
                return

            row.blob_sha = provenance.blob_sha
            row.provider = provenance.provider
            row.model = provenance.model
            row.prompt_version = provenance.prompt_version
            row.window_start_line = provenance.window_start
            row.window_end_line = provenance.window_end
            lifecycle = RemediationLifecycle(clock=self._clock)
            metadata: dict[str, object] = {
                "remediation_id": str(row.id),
                "finding_id": str(row.finding_id),
                "attempt_number": row.attempt_number,
            }
            if isinstance(outcome, _Proposed):
                row.edit_start_line = outcome.edit_start
                row.edit_end_line = outcome.edit_end
                row.diff = outcome.diff
                row.diff_sha256 = outcome.diff_sha256
                row.explanation = outcome.explanation
                row.model_confidence = outcome.model_confidence
                row.model_notes = outcome.model_notes
                row.checks = outcome.checks
                lifecycle.propose(row)
                action = AuditAction.REMEDIATION_PROPOSED
                metadata["diff_sha256"] = outcome.diff_sha256
                reason: str | None = None
            elif isinstance(outcome, _Rejected):
                lifecycle.reject(row, outcome.code)
                action = AuditAction.REMEDIATION_REJECTED
                reason = outcome.code.value
                metadata["reason_code"] = reason
            else:
                lifecycle.fail(row, outcome.code)
                action = AuditAction.REMEDIATION_FAILED
                reason = outcome.code.value
                metadata["reason_code"] = reason

            AuditService(session).record(
                organization_id=claimed.organization_id,
                action=action,
                actor_user_id=None,
                target_type="remediation",
                target_id=str(row.id),
                metadata=metadata,
            )
            status = row.status
            session.commit()

        _log.info(
            "remediation.worker.finished",
            remediation_id=str(claimed.remediation_id),
            finding_id=str(claimed.finding_id),
            status=status,
            reason_code=reason,
        )
