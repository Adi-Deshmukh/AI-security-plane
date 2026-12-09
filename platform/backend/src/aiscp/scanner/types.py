"""Core types for the regex pattern-matching scanner."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

SeverityName = Literal["critical", "high", "medium", "low", "info"]
SEVERITY_ORDER: Final[tuple[SeverityName, ...]] = ("info", "low", "medium", "high", "critical")

FileErrorCode = Literal[
    "engine_error", "file_time_budget", "invalid_path", "read_error", "ai_error"
]
SkipReason = Literal[
    "binary", "too_large", "not_utf8", "excluded", "symlink", "submodule", "no_rules"
]
PreferenceCategory = Literal["sast", "secrets"]


class RuleCategory(StrEnum):
    INJECTION = "injection"
    SECRETS = "secrets"
    CRYPTOGRAPHY = "cryptography"
    AUTH_SESSION = "auth_session"
    ACCESS_CONTROL = "access_control"
    DESERIALIZATION_NETWORK = "deserialization_network"
    MEMORY_SAFETY = "memory_safety"
    CONFIG_INFRASTRUCTURE = "config_infrastructure"
    INFORMATION_DISCLOSURE = "information_disclosure"
    BUSINESS_LOGIC = "business_logic"
    CLIENT_SIDE = "client_side"
    API_SECURITY = "api_security"
    LOGGING_MONITORING = "logging_monitoring"
    FILE_SYSTEM = "file_system"


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    cwe: str | None
    category: RuleCategory
    name: str
    severity: SeverityName
    patterns: tuple[re.Pattern[str], ...]
    extensions: frozenset[str]
    description: str
    remediation: str
    examples: tuple[str, ...]
    counter_examples: tuple[str, ...]

    @property
    def is_secret(self) -> bool:
        return self.category == RuleCategory.SECRETS

    @property
    def preference_category(self) -> PreferenceCategory:
        # Maps onto the Phase 1 scanning-preference keys; dependency scanning has no rules yet.
        return "secrets" if self.is_secret else "sast"


@dataclass(frozen=True, slots=True)
class RawMatch:
    rule: Rule
    line: int
    line_text: str
    span: tuple[int, int]


@dataclass(frozen=True, slots=True)
class FileError:
    path: str
    code: FileErrorCode
    message: str


FILE_ERROR_MESSAGES: Final[dict[FileErrorCode, str]] = {
    "engine_error": "Pattern engine failed while scanning this file.",
    "file_time_budget": "File exceeded the per-file pattern matching time budget.",
    "invalid_path": "Repository file path failed safety validation.",
    "read_error": "Repository file blob could not be read.",
    "ai_error": "AI analysis failed for this file after retries; regex rule results were kept.",
}


@dataclass(frozen=True, slots=True)
class FileScanResult:
    path: str
    matches: tuple[RawMatch, ...]
    error: FileError | None = None


class ScanAborted(Exception):
    """Raised when the overall scan deadline expires or shutdown/cancellation is requested."""

    def __init__(self, reason: Literal["timeout", "shutdown"]) -> None:
        self.reason: Literal["timeout", "shutdown"] = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class Deadline:
    monotonic_deadline: float
    should_stop: Callable[[], bool]
    clock: Callable[[], float] = time.monotonic

    def check(self) -> None:
        if self.should_stop():
            raise ScanAborted("shutdown")
        if self.clock() >= self.monotonic_deadline:
            raise ScanAborted("timeout")

    def remaining(self) -> float:
        return max(0.0, self.monotonic_deadline - self.clock())
