"""Unit tests for re-applying a reviewed remediation diff (quick 261209-u41)."""

from __future__ import annotations

import pytest

from aiscp.remediation.diff import build_unified_diff, diff_sha256
from aiscp.remediation.patching import (
    PatchConflict,
    PatchMismatch,
    apply_diff,
    apply_reviewed_diff,
)

PATH = "app/main.py"
ORIGINAL = "".join(f"line {n}\n" for n in range(1, 21))


def _patch(original: str, old: str, new: str) -> tuple[str, str]:
    patched = original.replace(old, new, 1)
    diff = build_unified_diff(PATH, original, patched, max_bytes=1 << 20)
    return patched, diff


def test_applies_to_identical_base_and_matches_sha() -> None:
    patched, diff = _patch(ORIGINAL, "line 10\n", "safe 10\n")
    result = apply_reviewed_diff(
        path=PATH,
        original=ORIGINAL,
        diff=diff,
        expected_sha256=diff_sha256(diff),
        base_unchanged=True,
    )
    assert result == patched


def test_preserves_crlf_line_endings() -> None:
    original = ORIGINAL.replace("\n", "\r\n")
    patched, diff = _patch(original, "line 10\r\n", "safe 10\r\nextra\r\n")
    assert apply_diff(original, diff) == patched
    assert "\r\nextra\r\n" in apply_diff(original, diff)


def test_unterminated_last_line_kept() -> None:
    original = "a\nb\nc"
    patched, diff = _patch(original, "c", "d")
    assert apply_diff(original, diff) == patched == "a\nb\nd"


def test_applies_with_offset_when_base_moved() -> None:
    _patched, diff = _patch(ORIGINAL, "line 10\n", "safe 10\n")
    moved = "new header 1\nnew header 2\n" + ORIGINAL
    result = apply_reviewed_diff(
        path=PATH,
        original=moved,
        diff=diff,
        expected_sha256=diff_sha256(diff),
        base_unchanged=False,
    )
    assert result == moved.replace("line 10\n", "safe 10\n")


def test_conflict_when_target_lines_changed_upstream() -> None:
    _patched, diff = _patch(ORIGINAL, "line 10\n", "safe 10\n")
    upstream = ORIGINAL.replace("line 10\n", "someone else 10\n")
    with pytest.raises(PatchConflict):
        apply_diff(upstream, diff)


def test_sha_mismatch_rejected_on_unchanged_base() -> None:
    _patched, diff = _patch(ORIGINAL, "line 10\n", "safe 10\n")
    with pytest.raises(PatchMismatch):
        apply_reviewed_diff(
            path=PATH,
            original=ORIGINAL,
            diff=diff,
            expected_sha256="0" * 64,
            base_unchanged=True,
        )


def test_garbage_diff_rejected() -> None:
    with pytest.raises(PatchConflict):
        apply_diff(ORIGINAL, "not a diff\n")
    with pytest.raises(PatchConflict):
        apply_diff(ORIGINAL, "")


def test_multiple_hunks() -> None:
    patched = ORIGINAL.replace("line 2\n", "two\n").replace("line 18\n", "eighteen\n")
    diff = build_unified_diff(PATH, ORIGINAL, patched, max_bytes=1 << 20)
    assert apply_diff(ORIGINAL, diff) == patched
