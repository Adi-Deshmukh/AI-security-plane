"""Contracts shared by the AI client, the file analyzer, the worker AI stage and the API.

Nothing in this module may ever hold a decrypted API key except ``AiProviderRuntime.api_key``,
which is a ``SecretStr`` excluded from ``repr``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from pydantic import SecretStr

LLM_SCANNER_NAME: Final = "aiscp-llm"


class AiStatus(StrEnum):
    """What the AI stage actually did for one scan (persisted in ``scans.ai_status``)."""

    RAN = "ran"
    PARTIAL = "partial"
    NOT_CONFIGURED = "not_configured"
    KEY_UNDECRYPTABLE = "key_undecryptable"
    AUTH_FAILED = "auth_failed"
    NOT_REQUESTED = "not_requested"
    # AI was configured and there were files to analyze, but none was analyzed (every request
    # failed or was skipped). Review WR-03: this must never look like a successful AI run.
    NONE_ANALYZED = "none_analyzed"
    # The stored provider configuration could not be turned into a client (unknown provider,
    # unsafe or missing openai_compatible base URL).
    CONFIG_INVALID = "config_invalid"


AI_DEGRADED_STATUSES: Final[frozenset[AiStatus]] = frozenset(
    {
        AiStatus.NOT_CONFIGURED,
        AiStatus.KEY_UNDECRYPTABLE,
        AiStatus.AUTH_FAILED,
        AiStatus.NONE_ANALYZED,
        AiStatus.CONFIG_INVALID,
    }
)

AI_NOTICES: Final[Mapping[AiStatus, str]] = {
    AiStatus.NOT_CONFIGURED: "AI analysis did not run: no AI provider or API key is configured.",
    AiStatus.KEY_UNDECRYPTABLE: (
        "AI analysis did not run: the stored AI API key could not be decrypted."
    ),
    AiStatus.AUTH_FAILED: (
        "AI provider rejected the API key; remaining files were not analyzed by AI."
    ),
    AiStatus.NOT_REQUESTED: "AI analysis not requested: SAST scanning is disabled in preferences.",
    AiStatus.NONE_ANALYZED: "AI analysis did not analyze any file; regex rule results were kept.",
    AiStatus.CONFIG_INVALID: (
        "AI analysis did not run: the AI provider configuration is invalid "
        "(check the provider and base URL in Settings)."
    ),
}


@dataclass(frozen=True, slots=True)
class AiProviderRuntime:
    """Resolved provider configuration plus the decrypted key, used only inside the worker."""

    provider: str
    model: str
    base_url: str | None
    api_key: SecretStr = field(repr=False)


@dataclass(frozen=True, slots=True)
class AiUnavailable:
    """The AI stage cannot run; ``status`` says why."""

    status: AiStatus


AiResolution = AiProviderRuntime | AiUnavailable


@dataclass(frozen=True, slots=True)
class AiScanSummary:
    """Secret-free provenance of the AI stage, stored in ``scans.ai_summary``."""

    status: AiStatus
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    files_analyzed: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    findings_reported: int = 0
    findings_rejected: int = 0
    hints_confirmed: int = 0
    hints_rejected: int = 0
    hints_unanswered: int = 0
    notices: tuple[str, ...] = ()

    @classmethod
    def not_run(cls, status: AiStatus) -> AiScanSummary:
        notice = AI_NOTICES.get(status)
        return cls(status=status, notices=(notice,) if notice else ())

    def to_json(self) -> dict[str, object]:
        return {
            "status": self.status.value,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "files_analyzed": self.files_analyzed,
            "files_skipped": self.files_skipped,
            "files_failed": self.files_failed,
            "findings_reported": self.findings_reported,
            "findings_rejected": self.findings_rejected,
            "hints_confirmed": self.hints_confirmed,
            "hints_rejected": self.hints_rejected,
            "hints_unanswered": self.hints_unanswered,
            "notices": list(self.notices),
        }
