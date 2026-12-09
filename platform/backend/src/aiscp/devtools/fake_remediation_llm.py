"""TEST ONLY: deterministic fake remediation provider for automated E2E runs.

Never used unless ``remediation_test_fake_llm`` is on, and that setting is rejected at startup
unless the environment is not production and the database name ends in ``_test``/``_e2e``. The
fake ignores the provider runtime, so the real API key is never read or sent anywhere.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Final

from aiscp.ai.client import CallBudget, LLMCancelledError, LLMClient
from aiscp.ai.types import AiProviderRuntime
from aiscp.core.config import Settings

FAKE_PROVENANCE: Final = ("test-fake", "fake-remediation-1")

_SLEEP_STEP_SECONDS: Final = 0.25
_TOTAL_SLEEP_SECONDS: Final = 4.0

_FINDING_LINES_RE: Final = re.compile(r"^Finding lines: (\d+)-(\d+)$", re.MULTILINE)
_PATH_BLOCK_RE: Final = re.compile(
    r"<<<UNTRUSTED_PATH_[0-9a-f]+\s*\n(.*?)\nUNTRUSTED_PATH_[0-9a-f]+>>>",
    re.DOTALL,
)


def _parse_request(user: str) -> tuple[str, int, int] | None:
    lines = _FINDING_LINES_RE.search(user)
    path_block = _PATH_BLOCK_RE.search(user)
    if lines is None or path_block is None:
        return None
    try:
        path = json.loads(path_block.group(1))
    except ValueError:
        return None
    if not isinstance(path, str) or not path:
        return None
    return path, int(lines.group(1)), int(lines.group(2))


class FakeRemediationLLMClient:
    """Returns a valid proposal for a well-formed remediation prompt after a short delay."""

    def __init__(self, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep
        self.provider = FAKE_PROVENANCE[0]
        self.model = FAKE_PROVENANCE[1]

    def _wait(self, budget: CallBudget) -> None:
        """Hold for a few seconds in small steps so a stop request is honoured promptly."""
        elapsed = 0.0
        while elapsed < _TOTAL_SLEEP_SECONDS:
            if budget.stopped():
                raise LLMCancelledError()
            self._sleep(_SLEEP_STEP_SECONDS)
            elapsed += _SLEEP_STEP_SECONDS

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self._wait(budget)
        parsed = _parse_request(user)
        if parsed is None:
            return "not json"
        path, start, end = parsed
        return json.dumps(
            {
                "file_path": path,
                "start_line": start,
                "end_line": end,
                "replacement": (
                    "# value moved to configuration (test-only fake remediation provider)"
                ),
                "explanation": (
                    "Test-only fake provider: replaced the flagged lines with a comment. "
                    "Rotate any exposed secret."
                ),
            }
        )

    def close(self) -> None:
        return None


def fake_remediation_client_factory(_runtime: AiProviderRuntime, _settings: Settings) -> LLMClient:
    """Client factory for the worker when the guarded fake switch is on (runtime ignored)."""
    return FakeRemediationLLMClient()
