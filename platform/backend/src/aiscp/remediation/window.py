"""Redacted context window for AI remediation (plan 04-02, AI-01).

Only a window of at most ``context_lines`` lines around the finding, from one file, is ever shown
to the model. The WHOLE file is masked before slicing so that a private-key block whose header
sits above the window is still redacted (``mask_prompt_lines`` is stateful across PEM blocks).

Line numbers are ``str.splitlines()`` numbering (1-based), identical to the regex engine and to
``Finding.line``. The unmasked window (``original_lines``) is kept for the worker to apply the
patch; it is excluded from ``repr`` so it never reaches logs or tracebacks.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from aiscp.ai.redact import mask_prompt_lines
from aiscp.scanner.types import Rule

WindowErrorCode = Literal["finding_line_out_of_range", "finding_span_too_large"]


class WindowError(ValueError):
    """The finding's line range cannot be windowed. ``code`` is safe to store and log."""

    def __init__(self, code: WindowErrorCode) -> None:
        super().__init__(code)
        self.code: WindowErrorCode = code


@dataclass(frozen=True, slots=True)
class PromptWindow:
    start_line: int
    end_line: int
    finding_line: int
    finding_end_line: int
    # Masked text, one entry per window line (start_line..end_line). Safe for the prompt.
    lines: tuple[str, ...]
    # Absolute line numbers whose masked text differs from the original (redacted or truncated).
    masked_lines: frozenset[int]
    # Unmasked window lines. Worker-internal only: never logged, never sent to the model.
    original_lines: tuple[str, ...] = field(repr=False)
    # sha256 of the original window lines joined by "\n".
    window_sha256: str
    total_lines: int


def build_window(
    text: str,
    *,
    finding_line: int,
    finding_end_line: int | None,
    context_lines: int,
    max_span_lines: int,
    secret_rules: Sequence[Rule],
) -> PromptWindow:
    """Masked window of ``text`` around the finding lines, with a digest of the original."""
    raw = tuple(text.splitlines())
    masked = mask_prompt_lines(text, secret_rules)
    if len(masked) != len(raw):  # mask_prompt_lines guarantees one entry per line
        raise RuntimeError("masked line count differs from file line count")

    finding_end = finding_line if finding_end_line is None else finding_end_line
    total = len(raw)
    if finding_line < 1 or finding_end < finding_line or finding_end > total:
        raise WindowError("finding_line_out_of_range")
    if finding_end - finding_line + 1 > max_span_lines:
        raise WindowError("finding_span_too_large")

    start = max(1, finding_line - max(0, context_lines))
    end = min(total, finding_end + max(0, context_lines))
    original_slice = raw[start - 1 : end]
    masked_slice = masked[start - 1 : end]
    changed = frozenset(
        start + i
        for i, (orig, shown) in enumerate(zip(original_slice, masked_slice, strict=True))
        if orig != shown
    )
    digest = hashlib.sha256("\n".join(original_slice).encode("utf-8")).hexdigest()
    return PromptWindow(
        start_line=start,
        end_line=end,
        finding_line=finding_line,
        finding_end_line=finding_end,
        lines=masked_slice,
        masked_lines=changed,
        original_lines=original_slice,
        window_sha256=digest,
        total_lines=total,
    )
