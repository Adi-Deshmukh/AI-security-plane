"""Scan outcome contract passed between the pure scan pipeline and DB persistence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from aiscp.ai.types import AiScanSummary, AiStatus
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import FileError
from aiscp.scans.models import ScanMode

FALLBACK_REASONS: Final[Mapping[str, str]] = {
    "no_previous_scan": "No previous completed scan; ran a full scan.",
    "before_unknown": (
        "Previous scan commit is no longer in the repository history; ran a full scan."
    ),
    "not_ancestor": (
        "History diverged since the previous scan (force-push or rebase); ran a full scan."
    ),
}


@dataclass(frozen=True, slots=True)
class ScanOutcome:
    """Complete result produced by executing a single scan against git objects."""

    effective_mode: ScanMode
    commit_sha: str
    before_sha: str | None
    fallback_reason: str | None
    tree_paths: frozenset[str] | None
    scanned_paths: frozenset[str]
    deleted_paths: frozenset[str]
    active_rule_ids: frozenset[str]
    findings: tuple[NormalizedFinding, ...]
    file_errors: tuple[FileError, ...]
    files_skipped: int
    engine_version: str
    ruleset_hash: str
    config_snapshot: Mapping[str, object]
    # Hybrid scanner provenance and reconcile inputs (quick task 261209-0o7, ADR 0007).
    ai: AiScanSummary = field(
        default_factory=lambda: AiScanSummary.not_run(AiStatus.NOT_CONFIGURED)
    )
    # Regex SAST fingerprints that the LLM confirmed or rejected in this scan. Reconcile leaves
    # existing rows with these fingerprints untouched (the LLM can never change finding status).
    hint_fingerprints: frozenset[str] = frozenset()
    # file path -> evidence_line_key of every line in that scanned file, for paths holding live
    # aiscp-llm findings. An aiscp-llm finding is FIXED only when its key is no longer present.
    llm_present_line_keys: Mapping[str, frozenset[str]] = field(default_factory=dict)
    scanner_label: str = SCANNER_NAME
    # Display-safe subject line of ``commit_sha`` (quick 261210-3ng); None when unreadable.
    commit_subject: str | None = None
