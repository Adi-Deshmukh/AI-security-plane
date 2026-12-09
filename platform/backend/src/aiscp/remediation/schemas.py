"""Response schemas for remediation attempts.

The response is deliberately minimal: no lease fields, no provider error text, no model notes
and nothing key-like. ``checks`` are rebuilt from the stored versioned JSON on every read, and
``accept_allowed`` is derived server-side from that JSON (never from a client flag).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ValidationError

from aiscp.remediation.codes import (
    CHECKS_SCHEMA_VERSION,
    VALIDATION_NOTICE,
    CheckName,
    CheckResult,
    RemediationState,
)
from aiscp.remediation.models import Remediation

RemediationStatus = Literal[
    "queued", "running", "proposed", "rejected", "failed", "accepted", "dismissed", "superseded"
]
_PATCH_VISIBLE_STATES = frozenset(
    {
        RemediationState.PROPOSED.value,
        RemediationState.ACCEPTED.value,
        RemediationState.DISMISSED.value,
        RemediationState.SUPERSEDED.value,
    }
)


class NewFindingOut(BaseModel):
    rule_id: str
    severity: str
    line: int


class PatchCheckOut(BaseModel):
    name: Literal["patch_guards", "originating_rule", "new_findings"]
    result: Literal["passed", "failed", "not_applicable"]
    rule_id: str | None = None
    line: int | None = None
    new_findings: list[NewFindingOut] = []


class ParsedChecks(BaseModel):
    """Stored checks JSON, schema_version 1."""

    checks: list[PatchCheckOut]
    threshold_severity: str | None = None


def parse_checks(raw: Mapping[str, Any] | None) -> ParsedChecks | None:
    """Parse stored checks JSON; ``None`` when missing, malformed or of an unknown version."""
    if raw is None or raw.get("schema_version") != CHECKS_SCHEMA_VERSION:
        return None
    try:
        return ParsedChecks.model_validate(
            {"checks": raw.get("checks"), "threshold_severity": raw.get("threshold_severity")}
        )
    except ValidationError:
        return None


def checks_allow_accept(raw: Mapping[str, Any] | None) -> bool:
    """True only for parseable checks JSON with no FAILED check."""
    parsed = parse_checks(raw)
    if parsed is None:
        return False
    return all(check.result != CheckResult.FAILED.value for check in parsed.checks)


def checks_have_failure(raw: Mapping[str, Any] | None) -> bool:
    """True when parseable checks JSON records at least one FAILED check."""
    parsed = parse_checks(raw)
    return parsed is not None and any(
        check.result == CheckResult.FAILED.value for check in parsed.checks
    )


_AUTO_PUBLISH_REQUIRED_PASSED: Final = frozenset(
    {CheckName.PATCH_GUARDS.value, CheckName.NEW_FINDINGS.value}
)


def checks_allow_auto_publish(raw: Mapping[str, Any] | None) -> bool:
    """Platform policy for auto-accepting a fix and opening its PR (quick 261209-x2e).

    No check may have FAILED, and the deterministic patch guards and the static re-scan must
    both have PASSED. ``originating_rule`` may be NOT_APPLICABLE: AI-detected findings have
    no rule to re-run. The PR body then labels that check as not verified. Merging always
    needs an operator.
    """
    parsed = parse_checks(raw)
    if parsed is None or not parsed.checks:
        return False
    if any(check.result == CheckResult.FAILED.value for check in parsed.checks):
        return False
    passed = {c.name for c in parsed.checks if c.result == CheckResult.PASSED.value}
    return passed >= _AUTO_PUBLISH_REQUIRED_PASSED


class RemediationOut(BaseModel):
    id: uuid.UUID
    finding_id: uuid.UUID
    repository_id: uuid.UUID
    attempt_number: int
    status: RemediationStatus
    reason_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    decided_at: datetime | None
    commit_sha: str
    file_path: str
    blob_sha: str | None
    provider: str | None
    model: str | None
    prompt_version: str | None
    diff: str | None
    diff_sha256: str | None
    explanation: str | None
    model_confidence: str | None
    edit_start_line: int | None
    edit_end_line: int | None
    checks: list[PatchCheckOut]
    threshold_severity: str | None
    static_only: Literal[True] = True
    validation_notice: Literal["No sandbox or runtime validation was performed."] = (
        VALIDATION_NOTICE
    )
    accept_allowed: bool

    @classmethod
    def from_model(cls, r: Remediation) -> RemediationOut:
        parsed = parse_checks(r.checks)
        # Rejected/failed attempts never expose model output: it failed deterministic guards.
        patch_visible = r.status in _PATCH_VISIBLE_STATES
        return cls(
            id=r.id,
            finding_id=r.finding_id,
            repository_id=r.repository_id,
            attempt_number=r.attempt_number,
            status=RemediationState(r.status).value,
            reason_code=r.reason_code,
            created_at=r.created_at,
            started_at=r.started_at,
            finished_at=r.finished_at,
            decided_at=r.decided_at,
            commit_sha=r.commit_sha,
            file_path=r.file_path,
            blob_sha=r.blob_sha,
            provider=r.provider,
            model=r.model,
            prompt_version=r.prompt_version,
            diff=r.diff if patch_visible else None,
            diff_sha256=r.diff_sha256 if patch_visible else None,
            explanation=r.explanation if patch_visible else None,
            model_confidence=r.model_confidence if patch_visible else None,
            edit_start_line=r.edit_start_line if patch_visible else None,
            edit_end_line=r.edit_end_line if patch_visible else None,
            checks=parsed.checks if parsed is not None and patch_visible else [],
            threshold_severity=(
                parsed.threshold_severity if parsed is not None and patch_visible else None
            ),
            accept_allowed=(
                r.status == RemediationState.PROPOSED.value and checks_allow_accept(r.checks)
            ),
        )


class RemediationListOut(BaseModel):
    current: RemediationOut | None
    history: list[RemediationOut]
    attempts_used: int
    attempt_cap: int
    eligible: bool
