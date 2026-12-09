"""Pure git-object scanning pipeline producing a ``ScanOutcome`` without DB access."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from aiscp.ai.client import LLMClient, build_llm_client
from aiscp.ai.prompt import PROMPT_VERSION
from aiscp.ai.types import (
    LLM_SCANNER_NAME,
    AiProviderRuntime,
    AiResolution,
    AiScanSummary,
    AiStatus,
    AiUnavailable,
)
from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.gitsource.acquire import (
    ChangeSet,
    LocalRepository,
    TreeEntry,
    resolve_branch_head,
    validate_branch_name,
    validate_sha,
)
from aiscp.gitsource.runner import GitCommandError, GitRunner
from aiscp.gitsource.source import CloneSource
from aiscp.gitsource.workspace import Workspace
from aiscp.scanner.engine import ENGINE_VERSION, SCANNER_NAME, PatternRuleEngine, ruleset_hash
from aiscp.scanner.files import (
    InvalidRepoPath,
    Skipped,
    decode_blob,
    is_excluded,
    select_rules,
    validate_repo_path,
)
from aiscp.scanner.normalize import (
    NormalizedFinding,
    evidence_line_key,
    normalize_file_matches,
)
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import (
    FILE_ERROR_MESSAGES,
    Deadline,
    FileError,
    FileScanResult,
    Rule,
    ScanAborted,
    SeverityName,
)
from aiscp.scans.models import ScanFailureCode, ScanMode
from aiscp.scans.outcome import FALLBACK_REASONS, ScanOutcome
from aiscp.worker.ai_stage import AI_SOURCE_EXTENSIONS, AiCandidate, run_ai_stage
from aiscp.worker.sources import PipelineFailure, RepositoryRef

_log = get_logger(__name__)

_AI_NOT_CONFIGURED: Final = AiUnavailable(AiStatus.NOT_CONFIGURED)

_REGULAR_MODES = frozenset({"100644", "100755"})
_SYMLINK_MODE = "120000"
_SUBMODULE_MODE = "160000"


class RunnerFactory(Protocol):
    """Factory protocol matching ``GitRunner`` construction inside a workspace."""

    def __call__(self, *, hooks_dir: object, home_dir: object) -> GitRunner: ...


@dataclass(frozen=True, slots=True)
class ScanInputs:
    """All inputs needed by ``ScanPipeline.execute``."""

    repo: RepositoryRef
    requested_mode: ScanMode
    requested_before_sha: str | None
    requested_after_sha: str | None
    min_severity: SeverityName
    enabled_categories: frozenset[str]
    excluded_globs: tuple[str, ...]
    max_file_size_bytes: int
    # Hybrid scanner inputs (quick task 261209-0o7). The default keeps regex-only behaviour.
    ai: AiResolution = _AI_NOT_CONFIGURED
    llm_watch_paths: frozenset[str] = frozenset()
    ignored_fingerprints: frozenset[str] = frozenset()


def _extension(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    dot = base.rfind(".")
    return base[dot:].lower() if dot > 0 else ""


def _sanitize_error_path(path: str) -> str:
    return path.encode("utf-8", errors="replace").decode("utf-8")[:512]


class ScanPipeline:
    """Executes repository acquisition, file classification, and pattern rules."""

    def __init__(
        self,
        settings: Settings,
        *,
        rules: Sequence[Rule] = (),
        runner_factory: Callable[..., GitRunner] = GitRunner,
        clock: Callable[[], float] = time.monotonic,
        llm_client_factory: Callable[[AiProviderRuntime, Settings], LLMClient] = build_llm_client,
    ) -> None:
        self._settings = settings
        self._rules = tuple(rules) if rules else default_ruleset()
        self._runner_factory = runner_factory
        self._clock = clock
        self._llm_client_factory = llm_client_factory

    def _ai_snapshot(self, summary: AiScanSummary) -> dict[str, object]:
        return {
            "status": summary.status.value,
            "provider": summary.provider,
            "model": summary.model,
            "prompt_version": summary.prompt_version,
            "scan_ai_max_files": self._settings.scan_ai_max_files,
            "scan_ai_max_file_chars": self._settings.scan_ai_max_file_chars,
        }

    def _remaining_timeout(self, deadline: Deadline) -> float:
        deadline.check()
        rem = deadline.monotonic_deadline - self._clock()
        if rem <= 0:
            raise ScanAborted("timeout")
        return min(float(self._settings.git_timeout_seconds), rem)

    def _check_repo_size(self, local: LocalRepository, deadline: Deadline) -> None:
        size_bytes = local.repository_size_bytes(timeout=self._remaining_timeout(deadline))
        limit_bytes = self._settings.scan_max_repo_mb * 1024 * 1024
        if size_bytes > limit_bytes:
            raise PipelineFailure(ScanFailureCode.REPO_TOO_LARGE)

    def _commit_subject(
        self, local: LocalRepository, target_sha: str, deadline: Deadline
    ) -> str | None:
        """Label only: a git failure here leaves the subject empty and never fails the scan."""
        try:
            return local.commit_subject(
                target_sha, timeout=min(10.0, self._remaining_timeout(deadline))
            )
        except GitCommandError as exc:
            _log.info("scan.pipeline.commit_subject_unavailable", error_class=type(exc).__name__)
            return None

    def execute(
        self,
        inputs: ScanInputs,
        source: CloneSource,
        deadline: Deadline,
    ) -> ScanOutcome:
        """Fetch objects into a disposable workspace and return a secret-free ``ScanOutcome``."""
        try:
            return self._execute_inner(inputs, source, deadline)
        except PipelineFailure:
            raise
        except ScanAborted as exc:
            if exc.reason == "shutdown":
                raise
            raise PipelineFailure(ScanFailureCode.SCAN_TIMEOUT) from exc
        except GitCommandError as exc:
            raise PipelineFailure(ScanFailureCode(exc.code)) from exc
        except Exception as exc:
            _log.warning(
                "scan.pipeline.unexpected_error",
                repository_id=str(inputs.repo.repository_id),
                error_class=type(exc).__name__,
            )
            raise PipelineFailure(ScanFailureCode.ENGINE_ERROR) from exc

    def _execute_inner(
        self,
        inputs: ScanInputs,
        source: CloneSource,
        deadline: Deadline,
    ) -> ScanOutcome:
        deadline.check()
        try:
            branch = validate_branch_name(inputs.repo.default_branch)
        except ValueError as exc:
            raise PipelineFailure(ScanFailureCode.GIT_NOT_FOUND) from exc

        active_rules = select_rules(
            self._rules,
            min_severity=inputs.min_severity,
            enabled_categories=inputs.enabled_categories,
        )
        secret_rules = tuple(rule for rule in self._rules if rule.is_secret)
        engine = PatternRuleEngine(active_rules)
        active_rule_ids = frozenset(rule.id for rule in active_rules)
        full_rules_hash = ruleset_hash(self._rules)

        ai: AiResolution = inputs.ai
        if isinstance(ai, AiProviderRuntime) and "sast" not in inputs.enabled_categories:
            ai = AiUnavailable(AiStatus.NOT_REQUESTED)
        ai_enabled = isinstance(ai, AiProviderRuntime)

        with Workspace.create(self._settings.scan_workdir_root) as ws:
            runner = self._runner_factory(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
            if inputs.requested_after_sha is not None:
                try:
                    target_sha = validate_sha(inputs.requested_after_sha)
                except ValueError as exc:
                    raise PipelineFailure(ScanFailureCode.COMMIT_NOT_FOUND) from exc
            else:
                target_sha = resolve_branch_head(
                    runner,
                    source,
                    branch,
                    cwd=ws.repo_dir,
                    timeout=self._remaining_timeout(deadline),
                )

            local = LocalRepository.init(
                runner,
                source,
                ws.repo_dir,
                timeout=self._remaining_timeout(deadline),
            )

            effective_mode, before_sha, fallback_reason, changeset = self._acquire_commits(
                local=local,
                branch=branch,
                target_sha=target_sha,
                inputs=inputs,
                deadline=deadline,
            )

            self._check_repo_size(local, deadline)
            commit_subject = self._commit_subject(local, target_sha, deadline)

            if effective_mode == ScanMode.INCREMENTAL and before_sha == target_sha:
                if isinstance(ai, AiProviderRuntime):
                    idle_ai = AiScanSummary(
                        status=AiStatus.RAN,
                        provider=ai.provider,
                        model=ai.model,
                        prompt_version=PROMPT_VERSION,
                        notices=("No changed files to analyze.",),
                    )
                else:
                    idle_ai = AiScanSummary.not_run(ai.status)
                config_snapshot: dict[str, object] = {
                    "min_severity": inputs.min_severity,
                    "enabled_categories": sorted(inputs.enabled_categories),
                    "excluded_globs": list(inputs.excluded_globs),
                    "max_file_size_bytes": inputs.max_file_size_bytes,
                    "scan_max_files": self._settings.scan_max_files,
                    "scan_max_repo_mb": self._settings.scan_max_repo_mb,
                    "partial_clone": local.partial_clone,
                    "ai": self._ai_snapshot(idle_ai),
                }
                return ScanOutcome(
                    effective_mode=effective_mode,
                    commit_sha=target_sha,
                    before_sha=before_sha,
                    fallback_reason=fallback_reason,
                    tree_paths=None,
                    scanned_paths=frozenset(),
                    deleted_paths=frozenset(),
                    active_rule_ids=active_rule_ids,
                    findings=(),
                    file_errors=(),
                    files_skipped=0,
                    engine_version=ENGINE_VERSION,
                    ruleset_hash=full_rules_hash,
                    commit_subject=commit_subject,
                    config_snapshot=config_snapshot,
                    ai=idle_ai,
                )

            tree_entries = local.list_tree(target_sha, timeout=self._remaining_timeout(deadline))
            regular_count = sum(
                1
                for entry in tree_entries
                if entry.object_type == "blob" and entry.mode in _REGULAR_MODES
            )
            if regular_count > self._settings.scan_max_files:
                raise PipelineFailure(ScanFailureCode.TOO_MANY_FILES)

            valid_tree_paths: set[str] = set()
            to_read: list[TreeEntry] = []
            scanned_paths: set[str] = set()
            file_errors: list[FileError] = []
            findings: list[NormalizedFinding] = []
            files_skipped = 0

            changed_set = (
                frozenset(changeset.added_or_modified)
                if changeset is not None and effective_mode == ScanMode.INCREMENTAL
                else None
            )

            for entry in tree_entries:
                deadline.check()
                if entry.mode == _SYMLINK_MODE:
                    files_skipped += 1
                    continue
                if entry.mode == _SUBMODULE_MODE or entry.object_type == "commit":
                    files_skipped += 1
                    continue
                if entry.object_type != "blob":
                    files_skipped += 1
                    continue
                try:
                    safe_path = validate_repo_path(entry.path)
                except InvalidRepoPath:
                    file_errors.append(
                        FileError(
                            path=_sanitize_error_path(entry.path),
                            code="invalid_path",
                            message=FILE_ERROR_MESSAGES["invalid_path"],
                        )
                    )
                    continue

                valid_tree_paths.add(safe_path)
                if changed_set is not None and safe_path not in changed_set:
                    continue
                if is_excluded(safe_path, inputs.excluded_globs):
                    files_skipped += 1
                    continue
                if not (
                    engine.rules_for(safe_path)
                    or (ai_enabled and _extension(safe_path) in AI_SOURCE_EXTENSIONS)
                    or safe_path in inputs.llm_watch_paths
                ):
                    files_skipped += 1
                    continue
                to_read.append(entry)

            ai_cap = self._settings.scan_ai_max_files
            hint_candidates: list[AiCandidate] = []
            plain_candidates: list[AiCandidate] = []
            skipped_over_cap = 0
            skipped_over_char_cap = 0
            llm_present_line_keys: dict[str, frozenset[str]] = {}

            for blob in local.read_blobs(
                to_read,
                max_bytes=inputs.max_file_size_bytes,
                timeout=self._remaining_timeout(deadline),
            ):
                deadline.check()
                if blob.data is None:
                    files_skipped += 1
                    continue
                decoded = decode_blob(blob.data, max_bytes=inputs.max_file_size_bytes)
                if isinstance(decoded, Skipped):
                    files_skipped += 1
                    continue
                scan_res = engine.scan_text(blob.path, decoded.text, deadline=deadline)
                if scan_res.error is not None:
                    file_errors.append(scan_res.error)
                    continue
                scanned_paths.add(blob.path)
                if blob.path in inputs.llm_watch_paths:
                    llm_present_line_keys[blob.path] = frozenset(
                        evidence_line_key(line, secret_rules) for line in decoded.text.splitlines()
                    )
                secret_hits = tuple(m for m in scan_res.matches if m.rule.is_secret)
                sast_hits = tuple(m for m in scan_res.matches if not m.rule.is_secret)
                # Secrets stay deterministic: always regex findings, never sent to the LLM.
                findings.extend(
                    normalize_file_matches(
                        inputs.repo.repository_id,
                        FileScanResult(path=blob.path, matches=secret_hits),
                        secret_rules=secret_rules,
                    )
                )
                sast_findings = tuple(
                    normalize_file_matches(
                        inputs.repo.repository_id,
                        FileScanResult(path=blob.path, matches=sast_hits),
                        secret_rules=secret_rules,
                    )
                )
                # Only recognized source/config types go to the provider (review CR-01): a regex
                # hit does not make an arbitrary file (.env, .json, .pem, ...) an AI candidate.
                is_candidate = ai_enabled and _extension(blob.path) in AI_SOURCE_EXTENSIONS
                if not is_candidate:
                    findings.extend(sast_findings)
                    continue
                if len(decoded.text) > self._settings.scan_ai_max_file_chars:
                    skipped_over_char_cap += 1
                    findings.extend(sast_findings)
                    continue
                bucket = hint_candidates if sast_hits else plain_candidates
                if len(bucket) >= ai_cap:
                    # Memory bound: the AI stage would skip it anyway (hint files go first).
                    skipped_over_cap += 1
                    findings.extend(sast_findings)
                    continue
                bucket.append(
                    AiCandidate(
                        path=blob.path,
                        text=decoded.text,
                        sast_hits=sast_hits,
                        sast_findings=sast_findings,
                    )
                )

            ai_result = run_ai_stage(
                resolution=ai,
                candidates=(*hint_candidates, *plain_candidates),
                skipped_over_char_cap=skipped_over_char_cap,
                skipped_over_cap=skipped_over_cap,
                repository_id=inputs.repo.repository_id,
                secret_rules=secret_rules,
                min_severity=inputs.min_severity,
                settings=self._settings,
                deadline=deadline,
                client_factory=self._llm_client_factory,
                ignored_fingerprints=inputs.ignored_fingerprints,
            )
            findings.extend(ai_result.findings)
            file_errors.extend(ai_result.file_errors)
            ai_summary = ai_result.summary

            deleted_paths: frozenset[str] = (
                frozenset(
                    _sanitize_error_path(p)
                    for p in (changeset.deleted if changeset is not None else ())
                )
                if effective_mode == ScanMode.INCREMENTAL
                else frozenset()
            )
            config_snapshot = {
                "min_severity": inputs.min_severity,
                "enabled_categories": sorted(inputs.enabled_categories),
                "excluded_globs": list(inputs.excluded_globs),
                "max_file_size_bytes": inputs.max_file_size_bytes,
                "scan_max_files": self._settings.scan_max_files,
                "scan_max_repo_mb": self._settings.scan_max_repo_mb,
                "partial_clone": local.partial_clone,
                "ai": self._ai_snapshot(ai_summary),
            }
            _log.info(
                "scan.pipeline.completed",
                repository_id=str(inputs.repo.repository_id),
                mode=effective_mode.value,
                files_scanned=len(scanned_paths),
                files_skipped=files_skipped,
                findings_count=len(findings),
                error_count=len(file_errors),
                ai_status=ai_summary.status.value,
                ai_files_analyzed=ai_summary.files_analyzed,
            )
            return ScanOutcome(
                effective_mode=effective_mode,
                commit_sha=target_sha,
                before_sha=before_sha,
                fallback_reason=fallback_reason,
                tree_paths=frozenset(valid_tree_paths) if effective_mode == ScanMode.FULL else None,
                scanned_paths=frozenset(scanned_paths),
                deleted_paths=deleted_paths,
                active_rule_ids=active_rule_ids,
                findings=tuple(findings),
                file_errors=tuple(file_errors),
                files_skipped=files_skipped,
                engine_version=ENGINE_VERSION,
                ruleset_hash=full_rules_hash,
                commit_subject=commit_subject,
                config_snapshot=config_snapshot,
                ai=ai_summary,
                hint_fingerprints=ai_result.hint_fingerprints,
                llm_present_line_keys=llm_present_line_keys,
                scanner_label=(
                    f"{LLM_SCANNER_NAME}+{SCANNER_NAME}"
                    if ai_summary.files_analyzed > 0
                    else SCANNER_NAME
                ),
            )

    def _acquire_commits(
        self,
        *,
        local: LocalRepository,
        branch: str,
        target_sha: str,
        inputs: ScanInputs,
        deadline: Deadline,
    ) -> tuple[ScanMode, str | None, str | None, ChangeSet | None]:
        if inputs.requested_mode == ScanMode.FULL:
            local.fetch_for_full(branch, target_sha, timeout=self._remaining_timeout(deadline))
            return ScanMode.FULL, None, None, None

        prev_sha = inputs.requested_before_sha or inputs.repo.last_scanned_sha
        if prev_sha is None:
            local.fetch_for_full(branch, target_sha, timeout=self._remaining_timeout(deadline))
            return ScanMode.FULL, None, FALLBACK_REASONS["no_previous_scan"], None

        local.fetch_for_incremental(branch, timeout=self._remaining_timeout(deadline))
        if not local.has_commit(target_sha, timeout=self._remaining_timeout(deadline)):
            local.fetch_commit(target_sha, timeout=self._remaining_timeout(deadline))
        if not local.has_commit(target_sha, timeout=self._remaining_timeout(deadline)):
            raise PipelineFailure(ScanFailureCode.COMMIT_NOT_FOUND)

        if not local.has_commit(prev_sha, timeout=self._remaining_timeout(deadline)):
            return ScanMode.FULL, None, FALLBACK_REASONS["before_unknown"], None
        if not local.is_ancestor(prev_sha, target_sha, timeout=self._remaining_timeout(deadline)):
            return ScanMode.FULL, None, FALLBACK_REASONS["not_ancestor"], None

        changeset = local.changed_files(
            prev_sha, target_sha, timeout=self._remaining_timeout(deadline)
        )
        return ScanMode.INCREMENTAL, prev_sha, None, changeset
