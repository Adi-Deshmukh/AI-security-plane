"""Remediation status, reason-code and check enums (Phase 4 contract).

Every value is lowercase snake_case, stored and returned verbatim; the frontend maps codes to
labels. This module deliberately imports nothing from SQLAlchemy so pure modules (patch guards,
static re-scan) can depend on it.
"""

from enum import StrEnum
from typing import Final


class RemediationState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PROPOSED = "proposed"
    REJECTED = "rejected"
    FAILED = "failed"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    # Reached only from ``proposed`` when the operator regenerates a reviewable proposal.
    SUPERSEDED = "superseded"


ACTIVE_REMEDIATION_STATES: Final[frozenset[RemediationState]] = frozenset(
    {RemediationState.QUEUED, RemediationState.RUNNING}
)
TERMINAL_REMEDIATION_STATES: Final[frozenset[RemediationState]] = frozenset(
    {
        RemediationState.PROPOSED,
        RemediationState.REJECTED,
        RemediationState.FAILED,
        RemediationState.ACCEPTED,
        RemediationState.DISMISSED,
        RemediationState.SUPERSEDED,
    }
)


class RemediationReasonCode(StrEnum):
    # rejected: the model answered, but its proposal failed a deterministic guard.
    SCHEMA_INVALID = "schema_invalid"
    RANGE_OUTSIDE_WINDOW = "range_outside_window"
    # The edit range covers a line the model only saw redacted/truncated and that is not part of
    # the finding's own range; applying it would delete code the model never saw.
    REDACTED_RANGE = "redacted_range"
    PATH_MISMATCH = "path_mismatch"
    PATH_ESCAPE = "path_escape"
    PATH_DENIED = "path_denied"
    BINARY_FILE = "binary_file"
    SIZE_LIMIT = "size_limit"
    APPLY_MISMATCH = "apply_mismatch"
    NON_UTF8 = "non_utf8"
    REDACTION_PLACEHOLDER = "redaction_placeholder"
    NO_OP = "no_op"
    # failed: no proposal could be produced or evaluated.
    AI_NOT_CONFIGURED = "ai_not_configured"
    PROVIDER_ERROR = "provider_error"
    PROVIDER_TIMEOUT = "provider_timeout"
    SOURCE_UNAVAILABLE = "source_unavailable"
    WORKER_LOST = "worker_lost"
    INTERNAL_ERROR = "internal_error"


REJECTED_REASON_CODES: Final[frozenset[RemediationReasonCode]] = frozenset(
    {
        RemediationReasonCode.SCHEMA_INVALID,
        RemediationReasonCode.RANGE_OUTSIDE_WINDOW,
        RemediationReasonCode.REDACTED_RANGE,
        RemediationReasonCode.PATH_MISMATCH,
        RemediationReasonCode.PATH_ESCAPE,
        RemediationReasonCode.PATH_DENIED,
        RemediationReasonCode.BINARY_FILE,
        RemediationReasonCode.SIZE_LIMIT,
        RemediationReasonCode.APPLY_MISMATCH,
        RemediationReasonCode.NON_UTF8,
        RemediationReasonCode.REDACTION_PLACEHOLDER,
        RemediationReasonCode.NO_OP,
    }
)
FAILED_REASON_CODES: Final[frozenset[RemediationReasonCode]] = frozenset(
    {
        RemediationReasonCode.AI_NOT_CONFIGURED,
        RemediationReasonCode.PROVIDER_ERROR,
        RemediationReasonCode.PROVIDER_TIMEOUT,
        RemediationReasonCode.SOURCE_UNAVAILABLE,
        RemediationReasonCode.WORKER_LOST,
        RemediationReasonCode.INTERNAL_ERROR,
    }
)


class CheckName(StrEnum):
    PATCH_GUARDS = "patch_guards"
    ORIGINATING_RULE = "originating_rule"
    NEW_FINDINGS = "new_findings"


class CheckResult(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


VALIDATION_NOTICE: Final = "No sandbox or runtime validation was performed."
CHECKS_SCHEMA_VERSION: Final = 1
