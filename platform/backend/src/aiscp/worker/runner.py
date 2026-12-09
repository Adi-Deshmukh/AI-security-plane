"""Worker execution loop with heartbeat renewal, cooperative cancellation, and fenced finalize."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.ai.resolve import resolve_ai_runtime
from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.ci.github_ci import GitHubCiClient
from aiscp.ci.service import CiInstallService
from aiscp.core.config import Settings
from aiscp.core.crypto import UndecryptableError
from aiscp.core.errors import AppError, NotFoundError
from aiscp.core.logging import get_logger
from aiscp.core.scope import Scope
from aiscp.findings.models import FindingHistory
from aiscp.findings.repository import FindingRepository
from aiscp.gitsource.source import CloneSource, InvalidTokenError
from aiscp.providers.base import InvalidCloneUrlError
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.publish import PullRequestService
from aiscp.remediation.service import RemediationService
from aiscp.repositories.models import CiStatus, Repository
from aiscp.scanner.types import Deadline, ScanAborted
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.scans.repository import ScanRepository
from aiscp.settings.models import CredentialKind
from aiscp.settings.service import CredentialService, ScanningPreferencesService
from aiscp.worker.pipeline import ScanInputs, ScanPipeline
from aiscp.worker.queue import ClaimedScan, JobQueue
from aiscp.worker.sources import PipelineFailure, RepositoryRef, clone_source_for

_log = get_logger(__name__)

_SENTINEL_ACTOR_ID = uuid.UUID(int=0)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ScanWorker:
    """Claims queued scans, executes ``ScanPipeline``, and persists fenced terminal outcomes."""

    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], Session],
        *,
        pipeline: ScanPipeline,
        worker_id: str,
        stop_event: threading.Event,
        clock: Callable[[], datetime] = _utcnow,
        monotonic_clock: Callable[[], float] = time.monotonic,
        ci_client_factory: Callable[[], GitHubCiClient] = GitHubCiClient,
        pull_client_factory: Callable[[], GitHubPullClient] = GitHubPullClient,
    ) -> None:
        self._settings = settings
        self._ci_client_factory = ci_client_factory
        self._pull_client_factory = pull_client_factory
        self._session_factory = session_factory
        self._pipeline = pipeline
        self._worker_id = worker_id
        self._stop_event = stop_event
        self._clock = clock
        self._mono_clock = monotonic_clock
        self._queue = JobQueue(session_factory, settings, worker_id, clock=clock)

    def _load_inputs(self, claimed: ClaimedScan) -> tuple[RepositoryRef, ScanInputs] | None:
        with self._session_factory() as session:
            repo = session.get(Repository, claimed.repository_id)
            if repo is None or repo.organization_id != claimed.organization_id:
                return None
            repo_ref = RepositoryRef(
                organization_id=repo.organization_id,
                repository_id=repo.id,
                owner=repo.owner,
                name=repo.name,
                clone_url=repo.clone_url,
                default_branch=repo.default_branch,
                can_read=repo.can_read,
                last_scanned_sha=repo.last_scanned_sha,
            )
            pref_scope = Scope(
                organization_id=claimed.organization_id,
                user_id=claimed.triggered_by or _SENTINEL_ACTOR_ID,
            )
            prefs = ScanningPreferencesService(session, self._settings).get(pref_scope)
            # Quick task 261209-0o7: the decrypted AI key lives only in this in-memory runtime.
            ai = resolve_ai_runtime(session, self._settings, pref_scope)
            findings = FindingRepository(session)
            inputs = ScanInputs(
                repo=repo_ref,
                requested_mode=ScanMode(claimed.requested_mode),
                requested_before_sha=claimed.requested_before_sha,
                requested_after_sha=claimed.requested_after_sha,
                min_severity=prefs.min_severity,
                enabled_categories=frozenset(prefs.enabled_categories),
                excluded_globs=tuple(prefs.excluded_globs),
                max_file_size_bytes=prefs.max_file_size_kb * 1024,
                ai=ai,
                llm_watch_paths=findings.live_llm_paths(repo.id, LLM_SCANNER_NAME),
                ignored_fingerprints=findings.ignored_fingerprints(repo.id),
            )
            return repo_ref, inputs

    def _resolve_clone_source(self, claimed: ClaimedScan, repo_ref: RepositoryRef) -> CloneSource:
        cred_scope = Scope(
            organization_id=claimed.organization_id,
            user_id=claimed.triggered_by or _SENTINEL_ACTOR_ID,
        )

        def _load_token() -> SecretStr:
            with self._session_factory() as session:
                try:
                    return CredentialService(session, self._settings).reveal_for_internal_use(
                        cred_scope,
                        CredentialKind.GITHUB_PAT.value,
                    )
                except (NotFoundError, UndecryptableError) as exc:
                    raise PipelineFailure(ScanFailureCode.TOKEN_MISSING) from exc

        try:
            return clone_source_for(self._settings, repo_ref, _load_token)
        except InvalidTokenError as exc:
            raise PipelineFailure(ScanFailureCode.GIT_AUTH) from exc
        except InvalidCloneUrlError as exc:
            raise PipelineFailure(ScanFailureCode.GIT_NOT_FOUND) from exc

    def _fenced_finalize(
        self,
        claimed: ClaimedScan,
        *,
        outcome: ScanOutcome | None = None,
        failure_code: ScanFailureCode | None = None,
    ) -> bool:
        """Persist the terminal state; True when the scan completed as an effective FULL scan."""
        with self._session_factory() as session:
            scan = ScanRepository(session).lock_for_update(claimed.scan_id)
            if (
                scan is None
                or scan.status != ScanState.RUNNING.value
                or scan.lease_owner != self._worker_id
                or scan.attempts != claimed.attempt
            ):
                _log.warning(
                    "scan.finalize.lease_lost",
                    scan_id=str(claimed.scan_id),
                    attempt=claimed.attempt,
                )
                return False

            scan.lease_owner = None
            scan.lease_expires_at = None
            scan.heartbeat_at = None
            lifecycle = ScanLifecycle(session, clock=self._clock)
            completed_full = False

            if scan.cancel_requested_at is not None:
                lifecycle.cancel(scan)
            elif outcome is not None:
                lifecycle.complete(scan, outcome)
                # Quick 261209-aut: in the same transaction, queue fix proposals for findings
                # that are new/reopened in this scan; the remediation worker picks them up.
                self._queue_auto_remediations(session, scan)
                completed_full = (
                    scan.status == ScanState.COMPLETED.value and scan.mode == ScanMode.FULL.value
                )
            elif failure_code is not None:
                lifecycle.fail(scan, failure_code)
            else:  # pragma: no cover - defensive
                lifecycle.fail(scan, ScanFailureCode.INTERNAL_ERROR)
            session.commit()
            return completed_full

    def _sync_pull_requests(self, claimed: ClaimedScan) -> None:
        """Sync this repository's open remediation PRs with GitHub (quick 261210-3ng).

        Own session and transaction, committed before the scan is finalized. Never raises: a
        failure only means the PR rows keep their last known state until the next scan.
        """
        scope = Scope(
            organization_id=claimed.organization_id,
            user_id=claimed.triggered_by or _SENTINEL_ACTOR_ID,
        )
        with self._session_factory() as session:
            try:
                PullRequestService(
                    session, self._settings, self._pull_client_factory()
                ).sync_open_for_repository(scope, claimed.repository_id)
                session.commit()
            except Exception as exc:
                session.rollback()
                _log.warning(
                    "remediation_pr_sync.error",
                    scan_id=str(claimed.scan_id),
                    error_class=type(exc).__name__,
                )

    def refresh_ci_workflows(self) -> int:
        """Bring every installed push-trigger workflow up to date (quick 261210-3ng).

        Runs once at worker start: a tunnel restart changes ``AISCP_PUBLIC_BASE_URL``, and
        restarting the worker then re-points every installed workflow at the new URL. Returns
        the number of workflows re-committed. A failure is logged per repository, never raised.
        """
        if not self._settings.ci_auto_install or self._settings.public_base_url is None:
            return 0
        with self._session_factory() as session:
            targets = list(
                session.execute(
                    select(Repository.id, Repository.organization_id).where(
                        Repository.ci_status == CiStatus.INSTALLED.value
                    )
                ).tuples()
            )
        changed = 0
        for repository_id, organization_id in targets:
            with self._session_factory() as session:
                scope = Scope(organization_id=organization_id, user_id=_SENTINEL_ACTOR_ID)
                try:
                    change = CiInstallService(
                        session, self._settings, self._ci_client_factory()
                    ).refresh_workflow(scope, repository_id)
                except AppError as exc:
                    _log.warning(
                        "ci.workflow.refresh_failed",
                        repository_id=str(repository_id),
                        code=exc.extra.get("code"),
                        status=exc.status,
                    )
                    continue
                session.commit()
                if change in ("created", "updated"):
                    changed += 1
        return changed

    def _maybe_install_ci(self, claimed: ClaimedScan) -> None:
        """Install the GitHub Actions push trigger after a completed FULL scan (261210-1uq).

        Runs after the finalize transaction committed, in its own session, so no GitHub call is
        made while the scan row is locked. A failure is logged with its fixed code and recorded
        on the repository (``ci_status=failed``); it never changes the scan's outcome.
        """
        settings = self._settings
        if not settings.ci_auto_install or settings.public_base_url is None:
            return
        with self._session_factory() as session:
            repo = session.get(Repository, claimed.repository_id)
            if repo is None or repo.organization_id != claimed.organization_id:
                return
            scope = Scope(
                organization_id=claimed.organization_id,
                user_id=claimed.triggered_by or _SENTINEL_ACTOR_ID,
            )
            service = CiInstallService(session, settings, self._ci_client_factory())
            try:
                if repo.ci_status == CiStatus.INSTALLED.value:
                    # Quick 261210-3ng: keep the installed workflow's URL current.
                    service.refresh_workflow(scope, repo.id)
                else:
                    service.install(scope, repo.id, system_actor=True)
            except AppError as exc:
                session.rollback()
                _log.warning(
                    "ci.auto_install.failed",
                    scan_id=str(claimed.scan_id),
                    repository_id=str(claimed.repository_id),
                    code=exc.extra.get("code"),
                    status=exc.status,
                )
            except Exception as exc:
                # The scan is already committed; an unexpected install error must not stop the
                # worker loop. Logged by class only (messages can carry upstream text).
                session.rollback()
                _log.warning(
                    "ci.auto_install.error",
                    scan_id=str(claimed.scan_id),
                    repository_id=str(claimed.repository_id),
                    error_class=type(exc).__name__,
                )

    def _queue_auto_remediations(self, session: Session, scan: Scan) -> None:
        """Queue fix proposals after this completed scan.

        History rows for this scan with ``to_status`` open/reopened are exactly the reconcile
        transitions for new findings (from null) and reopened ones (from fixed/removed); they
        go first. The service then adds the repository's open findings that never had an
        attempt (quick 261209-x2e), so a scan with nothing new still drains that backlog.
        """
        finding_ids = list(
            session.scalars(
                select(FindingHistory.finding_id)
                .where(
                    FindingHistory.scan_id == scan.id,
                    FindingHistory.to_status.in_(("open", "reopened")),
                )
                .distinct()
            )
        )
        queued = RemediationService(session, self._settings).queue_auto_for_findings(
            scan.organization_id, finding_ids, scan_id=scan.id, repository_id=scan.repository_id
        )
        _log.info(
            "remediation.auto.queued",
            scan_id=str(scan.id),
            considered=len(finding_ids),
            queued=queued,
        )

    def _wait_test_hold(
        self,
        claimed: ClaimedScan,
        deadline: Deadline,
        on_cancel_requested: Callable[[], None],
    ) -> None:
        hold = self._settings.scan_test_hold_seconds
        if hold <= 0.0:
            return
        hold_end = time.monotonic() + hold
        next_cancel_poll = 0.0
        while time.monotonic() < hold_end:
            deadline.check()
            now_mono = time.monotonic()
            if now_mono >= next_cancel_poll:
                if self._queue.cancel_requested(claimed):
                    on_cancel_requested()
                    raise ScanAborted("shutdown")
                next_cancel_poll = now_mono + 0.25
            self._stop_event.wait(min(0.05, max(0.0, hold_end - now_mono)))

    def run_once(self) -> bool:
        """Recover expired leases and run at most one claimed scan; return True if claimed."""
        self._queue.recover_expired()
        claimed = self._queue.claim()
        if claimed is None:
            return False

        loaded = self._load_inputs(claimed)
        if loaded is None:
            self._fenced_finalize(claimed, failure_code=ScanFailureCode.GIT_NOT_FOUND)
            return True
        repo_ref, inputs = loaded
        if not repo_ref.can_read:
            self._fenced_finalize(claimed, failure_code=ScanFailureCode.NOT_READABLE)
            return True

        try:
            source = self._resolve_clone_source(claimed, repo_ref)
        except PipelineFailure as exc:
            self._fenced_finalize(claimed, failure_code=exc.code)
            return True

        lease_lost = False
        cancel_flag = False
        done_event = threading.Event()
        wake_seconds = min(max(0.05, self._settings.scan_lease_seconds / 3.0), 5.0)

        def _set_cancel() -> None:
            nonlocal cancel_flag
            cancel_flag = True

        def _heartbeat_loop() -> None:
            nonlocal lease_lost
            while not done_event.wait(wake_seconds):
                if self._stop_event.is_set():
                    break
                try:
                    if self._queue.cancel_requested(claimed):
                        _set_cancel()
                        break
                    if not self._queue.heartbeat(claimed):
                        lease_lost = True
                        break
                except Exception as exc:
                    _log.warning(
                        "scan.heartbeat.error",
                        scan_id=str(claimed.scan_id),
                        error_class=type(exc).__name__,
                    )

        hb_thread = threading.Thread(
            target=_heartbeat_loop,
            name=f"aiscp-hb-{claimed.scan_id}",
            daemon=True,
        )
        hb_thread.start()

        deadline = Deadline(
            monotonic_deadline=self._mono_clock() + self._settings.scan_timeout_seconds,
            should_stop=lambda: self._stop_event.is_set() or lease_lost or cancel_flag,
            clock=self._mono_clock,
        )

        outcome: ScanOutcome | None = None
        failure_code: ScanFailureCode | None = None
        aborted_shutdown = False
        try:
            self._wait_test_hold(claimed, deadline, _set_cancel)
            try:
                outcome = self._pipeline.execute(inputs, source, deadline)
                # While the heartbeat still holds the lease and before finalize: the auto-queue
                # must see PRs merged or closed on GitHub in their real state.
                self._sync_pull_requests(claimed)
            except PipelineFailure, ScanAborted:
                raise
            except Exception as exc:
                _log.warning(
                    "scan.worker.pipeline_error",
                    scan_id=str(claimed.scan_id),
                    error_class=type(exc).__name__,
                )
                failure_code = ScanFailureCode.ENGINE_ERROR
        except PipelineFailure as exc:
            failure_code = exc.code
        except ScanAborted as exc:
            if exc.reason == "shutdown":
                aborted_shutdown = True
            else:
                failure_code = ScanFailureCode.SCAN_TIMEOUT
        except Exception as exc:
            _log.warning(
                "scan.worker.unexpected_error",
                scan_id=str(claimed.scan_id),
                error_class=type(exc).__name__,
            )
            failure_code = ScanFailureCode.INTERNAL_ERROR
        finally:
            done_event.set()
            hb_thread.join(timeout=5.0)

        if lease_lost and not cancel_flag:
            _log.warning(
                "scan.finalize.lease_lost",
                scan_id=str(claimed.scan_id),
                attempt=claimed.attempt,
            )
            return True

        if aborted_shutdown and not cancel_flag:
            self._queue.release(claimed)
            return True

        if self._fenced_finalize(claimed, outcome=outcome, failure_code=failure_code):
            self._maybe_install_ci(claimed)
        return True

    def run_forever(self) -> None:
        """Continuously recover and run queued scans until ``stop_event`` is set."""
        self.refresh_ci_workflows()
        while not self._stop_event.is_set():
            processed = self.run_once()
            if not processed:
                self._stop_event.wait(self._settings.worker_poll_interval_seconds)
