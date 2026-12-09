"""Deterministic patch guards for AI remediation proposals (plan 04-03, AI-03).

The model's proposal is untrusted. These pure functions (no I/O, no network, no git, no code
execution) decide whether a proposal may be turned into a patch. Every rejection carries one
specific :class:`RemediationReasonCode`; no proposal content is ever echoed in a rejection.

Line numbers are ``str.splitlines()`` numbering (1-based), the same as the regex engine,
``Finding.line`` and :mod:`aiscp.remediation.window`.

``apply_and_guard`` evaluates in this order; the first failure wins:

1. ``path_mismatch``: the proposal names a file other than the finding's file (exact compare).
2. ``range_outside_window``: the edit range is not inside the window the model was shown.
3. ``range_outside_window``: the edit range neither overlaps nor touches the finding lines
   (``start <= finding_end + 1 and end >= finding_line - 1``).
4. ``redacted_range``: the edit covers a masked (redacted/truncated) line that is not one of the
   finding's own lines. The model never saw that line's real content.
5. ``redaction_placeholder``: the replacement contains ``[REDACTED]`` or ``[TRUNCATED]``.
6. ``non_utf8``: the replacement contains NUL or cannot be encoded as UTF-8 (lone surrogates).
7. ``size_limit``: replacement bytes, or removed + inserted line count, exceed the limits.
8. ``apply_mismatch``: the edit ends past the end of the file, or the window digest recomputed
   from the current file differs from the digest of the window shown to the model.
9. ``size_limit``: the patched file (BOM included) exceeds ``max_file_bytes``.
10. ``no_op``: the patched text equals the original text.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from aiscp.ai.redact import TRUNCATED_MARKER
from aiscp.core.redaction import REDACTED
from aiscp.remediation.codes import RemediationReasonCode
from aiscp.scanner.files import (
    DecodedText,
    InvalidRepoPath,
    decode_blob,
    is_excluded,
    validate_repo_path,
)

_UTF8_BOM: Final = b"\xef\xbb\xbf"
# Git tree entry modes that never point at a regular file (see worker/pipeline.py).
_SYMLINK_MODE: Final = "120000"
_SUBMODULE_MODE: Final = "160000"
_NEWLINES: Final = ("\r\n", "\n", "\r")
_TRUNCATED_TOKEN: Final = TRUNCATED_MARKER.strip()

Code = RemediationReasonCode


@dataclass(frozen=True, slots=True)
class GuardRejected:
    code: RemediationReasonCode


@dataclass(frozen=True, slots=True)
class DecodedOriginal:
    # File text with any UTF-8 BOM removed; ``bom`` records whether one must be re-attached.
    text: str
    bom: bool


@dataclass(frozen=True, slots=True)
class GuardOk:
    patched_text: str
    patched_bytes: bytes
    edit_start: int
    edit_end: int
    # Last line of the replacement in the patched file; ``edit_start - 1`` for a pure deletion.
    new_end_line: int


@dataclass(frozen=True, slots=True)
class GuardLimits:
    max_changed_lines: int
    max_replacement_bytes: int
    max_file_bytes: int


class WindowLike(Protocol):
    """Structural view of ``remediation.window.PromptWindow`` used by the guards."""

    @property
    def start_line(self) -> int: ...
    @property
    def end_line(self) -> int: ...
    @property
    def masked_lines(self) -> frozenset[int]: ...
    @property
    def window_sha256(self) -> str: ...


class ProposalLike(Protocol):
    """Structural view of ``remediation.proposal.RemediationProposal`` used by the guards."""

    @property
    def file_path(self) -> str: ...
    @property
    def start_line(self) -> int: ...
    @property
    def end_line(self) -> int: ...
    @property
    def replacement(self) -> str: ...


def check_target_path(
    path: str, *, tree_mode: str, object_type: str, denied_globs: Sequence[str]
) -> GuardRejected | None:
    """Pre-flight check of the finding's file, run before any model call.

    Unsafe paths, symlinks, submodules and non-blob entries are ``path_escape``; files matching
    ``denied_globs`` (git internals, CI configuration, lockfiles) are ``path_denied``.
    """
    try:
        validate_repo_path(path)
    except InvalidRepoPath:
        return GuardRejected(Code.PATH_ESCAPE)
    if tree_mode in (_SYMLINK_MODE, _SUBMODULE_MODE) or object_type != "blob":
        return GuardRejected(Code.PATH_ESCAPE)
    if is_excluded(path, denied_globs):
        return GuardRejected(Code.PATH_DENIED)
    return None


def decode_original(data: bytes, *, max_file_bytes: int) -> DecodedOriginal | GuardRejected:
    """Decode the original blob; ``decode_blob`` strips a BOM silently, so record it here."""
    decoded = decode_blob(data, max_bytes=max_file_bytes)
    if isinstance(decoded, DecodedText):
        return DecodedOriginal(text=decoded.text, bom=data.startswith(_UTF8_BOM))
    match decoded.reason:
        case "too_large":
            return GuardRejected(Code.SIZE_LIMIT)
        case "binary":
            return GuardRejected(Code.BINARY_FILE)
        case _:
            return GuardRejected(Code.NON_UTF8)


def _line_ending(line: str) -> str:
    """Terminator of a ``splitlines(keepends=True)`` entry ("" for an unterminated last line)."""
    body = line.splitlines()
    return line[len(body[0]) :] if body else line


def _file_newline(lines: Sequence[str]) -> str:
    for line in lines:
        ending = _line_ending(line)
        if ending in _NEWLINES:
            return ending
    return "\n"


def _encodes_as_utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def apply_and_guard(
    *,
    original: DecodedOriginal,
    finding_path: str,
    finding_line: int,
    finding_end_line: int,
    window: WindowLike,
    proposal: ProposalLike,
    limits: GuardLimits,
) -> GuardOk | GuardRejected:
    """Guard ``proposal`` against the finding and window, then splice it into ``original``.

    See the module docstring for the evaluation order. Line endings of the replaced region are
    preserved: inserted lines use the ending of line ``start_line`` (or the file's first newline
    style when that line is the unterminated last line), and the last inserted line takes the
    ending of line ``end_line``, so an unterminated final line stays unterminated.
    """
    start, end, replacement = proposal.start_line, proposal.end_line, proposal.replacement

    if proposal.file_path != finding_path:
        return GuardRejected(Code.PATH_MISMATCH)
    if start < window.start_line or end > window.end_line or start > end:
        return GuardRejected(Code.RANGE_OUTSIDE_WINDOW)
    if not (start <= finding_end_line + 1 and end >= finding_line - 1):
        return GuardRejected(Code.RANGE_OUTSIDE_WINDOW)
    if any(
        start <= n <= end and not finding_line <= n <= finding_end_line for n in window.masked_lines
    ):
        return GuardRejected(Code.REDACTED_RANGE)
    if REDACTED in replacement or _TRUNCATED_TOKEN in replacement:
        return GuardRejected(Code.REDACTION_PLACEHOLDER)
    if "\x00" in replacement or not _encodes_as_utf8(replacement):
        return GuardRejected(Code.NON_UTF8)

    replacement_lines = replacement.splitlines()
    if len(replacement.encode("utf-8")) > limits.max_replacement_bytes:
        return GuardRejected(Code.SIZE_LIMIT)
    if (end - start + 1) + len(replacement_lines) > limits.max_changed_lines:
        return GuardRejected(Code.SIZE_LIMIT)

    lines = original.text.splitlines(keepends=True)
    if end > len(lines):
        return GuardRejected(Code.APPLY_MISMATCH)
    bare = original.text.splitlines()
    window_text = "\n".join(bare[window.start_line - 1 : window.end_line])
    if hashlib.sha256(window_text.encode("utf-8")).hexdigest() != window.window_sha256:
        return GuardRejected(Code.APPLY_MISMATCH)

    start_ending = _line_ending(lines[start - 1])
    separator = start_ending if start_ending in _NEWLINES else _file_newline(lines)
    final_ending = _line_ending(lines[end - 1])
    inserted = [line + separator for line in replacement_lines]
    if inserted:
        inserted[-1] = replacement_lines[-1] + final_ending
    patched_text = "".join([*lines[: start - 1], *inserted, *lines[end:]])

    patched_bytes = (_UTF8_BOM if original.bom else b"") + patched_text.encode("utf-8")
    if len(patched_bytes) > limits.max_file_bytes:
        return GuardRejected(Code.SIZE_LIMIT)
    if patched_text == original.text:
        return GuardRejected(Code.NO_OP)

    return GuardOk(
        patched_text=patched_text,
        patched_bytes=patched_bytes,
        edit_start=start,
        edit_end=end,
        new_end_line=start + len(replacement_lines) - 1,
    )
