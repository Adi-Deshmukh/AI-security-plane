"""Platform-built unified diff and digest for remediation proposals (plan 04-03, AI-02).

The model never supplies a diff. The platform builds it from the original and the guarded,
patched text, and stores its sha256 so later stages (review, Phase 5 PR creation) can prove they
act on exactly the reviewed change.

Display format (git-compatible, ``n=3`` context lines):

* headers ``--- a/{path}`` / ``+++ b/{path}``;
* every line terminator (``\\r\\n``, ``\\r`` and the other ``str.splitlines`` separators) is
  normalised to ``\\n`` so carriage returns never leak into the rendered text. A change that only
  alters line endings is therefore invisible and raises :class:`DiffEmpty`;
* an unterminated final line is followed by ``\\ No newline at end of file``.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Iterator
from typing import Final

NO_NEWLINE_MARKER: Final = "\\ No newline at end of file\n"
CONTEXT_LINES: Final = 3


class DiffTooLarge(ValueError):
    """The diff exceeds the configured byte limit (the caller maps this to ``size_limit``)."""


class DiffEmpty(ValueError):
    """Original and patched text render identically (the caller maps this to ``no_op``)."""


def _display_lines(text: str) -> list[str]:
    """Lines with terminators normalised to "\\n"; an unterminated last line has none."""
    result: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.splitlines()[0] if line.splitlines() else ""
        result.append(body + "\n" if body != line else body)
    return result


def _with_markers(diff_lines: Iterator[str]) -> Iterator[str]:
    for line in diff_lines:
        if line.endswith("\n"):
            yield line
        else:
            # Only a content line built from an unterminated final line lacks a terminator.
            yield line + "\n"
            yield NO_NEWLINE_MARKER


def build_unified_diff(path: str, original: str, patched: str, *, max_bytes: int) -> str:
    """Unified diff of ``original`` -> ``patched`` for repository file ``path``."""
    diff = "".join(
        _with_markers(
            difflib.unified_diff(
                _display_lines(original),
                _display_lines(patched),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                n=CONTEXT_LINES,
            )
        )
    )
    if not diff:
        raise DiffEmpty("original and patched text render identically")
    if len(diff.encode("utf-8")) > max_bytes:
        raise DiffTooLarge("diff exceeds the configured byte limit")
    return diff


def diff_sha256(diff: str) -> str:
    """Lowercase hex sha256 of the UTF-8 encoded diff text."""
    return hashlib.sha256(diff.encode("utf-8")).hexdigest()
