"""Deterministic patch guards (plan 04-03, AI-03)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import pytest

from aiscp.remediation.codes import REJECTED_REASON_CODES, RemediationReasonCode
from aiscp.remediation.guards import (
    DecodedOriginal,
    GuardLimits,
    GuardOk,
    GuardRejected,
    apply_and_guard,
    check_target_path,
    decode_original,
)
from aiscp.remediation.proposal import RemediationProposal
from aiscp.remediation.window import build_window
from aiscp.scanner.rules import default_ruleset

Code = RemediationReasonCode

DENIED: tuple[str, ...] = (
    ".git/**",
    ".github/workflows/**",
    "**/package-lock.json",
    "**/yarn.lock",
)
LIMITS = GuardLimits(max_changed_lines=60, max_replacement_bytes=8192, max_file_bytes=1_000_000)


@dataclass(frozen=True)
class Window:
    start_line: int
    end_line: int
    masked_lines: frozenset[int]
    window_sha256: str


@dataclass(frozen=True)
class Proposal:
    file_path: str
    start_line: int
    end_line: int
    replacement: str


@dataclass(frozen=True)
class Case:
    text: str
    finding_line: int = 10
    finding_end_line: int = 10
    window_start: int = 1
    window_end: int = 20
    masked: frozenset[int] = field(default_factory=frozenset)
    bom: bool = False


def _lines(n: int) -> str:
    return "".join(f"value_{i} = compute({i})\n" for i in range(1, n + 1))


def _window(case: Case, *, digest: str | None = None) -> Window:
    lines = case.text.splitlines()[case.window_start - 1 : case.window_end]
    real = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    return Window(case.window_start, case.window_end, case.masked, digest or real)


def _apply(
    case: Case,
    *,
    start: int,
    end: int,
    replacement: str,
    path: str = "src/app.py",
    limits: GuardLimits = LIMITS,
    digest: str | None = None,
) -> GuardOk | GuardRejected:
    return apply_and_guard(
        original=DecodedOriginal(text=case.text, bom=case.bom),
        finding_path="src/app.py",
        finding_line=case.finding_line,
        finding_end_line=case.finding_end_line,
        window=_window(case, digest=digest),
        proposal=Proposal(path, start, end, replacement),
        limits=limits,
    )


def _rejected(result: GuardOk | GuardRejected) -> RemediationReasonCode:
    assert isinstance(result, GuardRejected), result
    return result.code


# --- check_target_path -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "mode", "object_type"),
    [
        ("../etc/passwd", "100644", "blob"),
        ("/abs/file.py", "100644", "blob"),
        ("src\\app.py", "100644", "blob"),
        ("src/link.py", "120000", "blob"),
        ("vendor/sub", "160000", "commit"),
        ("vendor/sub", "160000", "blob"),
        ("src", "040000", "tree"),
    ],
)
def test_check_target_path_path_escape(path: str, mode: str, object_type: str) -> None:
    result = check_target_path(path, tree_mode=mode, object_type=object_type, denied_globs=DENIED)
    assert result == GuardRejected(Code.PATH_ESCAPE)


@pytest.mark.parametrize(
    "path",
    [".github/workflows/ci.yml", "package-lock.json", "web/yarn.lock", ".git/config"],
)
def test_check_target_path_path_denied(path: str) -> None:
    result = check_target_path(path, tree_mode="100644", object_type="blob", denied_globs=DENIED)
    assert result == GuardRejected(Code.PATH_DENIED)


@pytest.mark.parametrize("mode", ["100644", "100755"])
def test_check_target_path_allows_regular_file(mode: str) -> None:
    assert (
        check_target_path("src/app.py", tree_mode=mode, object_type="blob", denied_globs=DENIED)
        is None
    )


# --- decode_original ---------------------------------------------------------------------------


def test_decode_original_binary_file() -> None:
    assert decode_original(b"\x00abc", max_file_bytes=1024) == GuardRejected(Code.BINARY_FILE)


def test_decode_original_non_utf8() -> None:
    assert decode_original(b"abc\xff\xfe", max_file_bytes=1024) == GuardRejected(Code.NON_UTF8)


def test_decode_original_size_limit() -> None:
    assert decode_original(b"a" * 2048, max_file_bytes=1024) == GuardRejected(Code.SIZE_LIMIT)


def test_decode_original_strips_and_records_bom() -> None:
    result = decode_original(b"\xef\xbb\xbfx = 1\n", max_file_bytes=1024)
    assert result == DecodedOriginal(text="x = 1\n", bom=True)


def test_decode_original_plain_text() -> None:
    assert decode_original(b"x = 1\n", max_file_bytes=1024) == DecodedOriginal("x = 1\n", False)


# --- apply_and_guard: rejections ---------------------------------------------------------------


def test_path_mismatch() -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement="x = 1", path="src/other.py")) == (
        Code.PATH_MISMATCH
    )


def test_path_mismatch_is_exact_string_compare() -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement="x", path="./src/app.py")) == (
        Code.PATH_MISMATCH
    )


@pytest.mark.parametrize(("start", "end"), [(4, 10), (10, 17)])
def test_range_outside_window(start: int, end: int) -> None:
    case = Case(_lines(30), window_start=5, window_end=15)
    assert _rejected(_apply(case, start=start, end=end, replacement="x")) == (
        Code.RANGE_OUTSIDE_WINDOW
    )


@pytest.mark.parametrize(("start", "end"), [(1, 8), (12, 20)])
def test_range_inside_window_but_away_from_finding(start: int, end: int) -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=start, end=end, replacement="x")) == (
        Code.RANGE_OUTSIDE_WINDOW
    )


@pytest.mark.parametrize(("start", "end"), [(9, 9), (11, 11), (1, 9), (11, 20)])
def test_range_adjacent_to_finding_allowed(start: int, end: int) -> None:
    case = Case(_lines(20))
    assert isinstance(_apply(case, start=start, end=end, replacement="x = 1"), GuardOk)


def test_redacted_range_outside_finding_rejected() -> None:
    case = Case(_lines(20), masked=frozenset({11}))
    assert _rejected(_apply(case, start=10, end=11, replacement="x = 1")) == Code.REDACTED_RANGE


def test_masked_finding_line_itself_allowed() -> None:
    case = Case(_lines(20), masked=frozenset({10}))
    result = _apply(case, start=10, end=10, replacement='TOKEN = os.environ["TOKEN"]')
    assert isinstance(result, GuardOk)


@pytest.mark.parametrize("marker", ["[REDACTED]", "[TRUNCATED]"])
def test_redaction_placeholder(marker: str) -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement=f"KEY = '{marker}'")) == (
        Code.REDACTION_PLACEHOLDER
    )


@pytest.mark.parametrize("replacement", ["x = '\ud800'", "x = '\x00'"])
def test_non_utf8_replacement(replacement: str) -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement=replacement)) == Code.NON_UTF8


def test_size_limit_changed_lines() -> None:
    case = Case(_lines(20))
    limits = GuardLimits(max_changed_lines=5, max_replacement_bytes=8192, max_file_bytes=10**6)
    # 1 removed line + 5 replacement lines = 6 changed lines > 5.
    replacement = "\n".join(f"a{i} = {i}" for i in range(5))
    assert _rejected(_apply(case, start=10, end=10, replacement=replacement, limits=limits)) == (
        Code.SIZE_LIMIT
    )


def test_size_limit_changed_lines_at_limit_allowed() -> None:
    case = Case(_lines(20))
    limits = GuardLimits(max_changed_lines=5, max_replacement_bytes=8192, max_file_bytes=10**6)
    replacement = "\n".join(f"a{i} = {i}" for i in range(4))
    assert isinstance(
        _apply(case, start=10, end=10, replacement=replacement, limits=limits), GuardOk
    )


def test_size_limit_replacement_bytes() -> None:
    case = Case(_lines(20))
    limits = GuardLimits(max_changed_lines=60, max_replacement_bytes=64, max_file_bytes=10**6)
    # 40 characters but 120 UTF-8 bytes: the limit is in bytes, not characters.
    replacement = "x = '" + "€" * 40 + "'"
    assert _rejected(_apply(case, start=10, end=10, replacement=replacement, limits=limits)) == (
        Code.SIZE_LIMIT
    )


def test_size_limit_patched_file_bytes() -> None:
    text = _lines(20)
    case = Case(text)
    size = len(text.encode("utf-8"))
    limits = GuardLimits(max_changed_lines=60, max_replacement_bytes=8192, max_file_bytes=size)
    replacement = "value_10 = compute(10)  # grown by a comment"
    assert _rejected(_apply(case, start=10, end=10, replacement=replacement, limits=limits)) == (
        Code.SIZE_LIMIT
    )


def test_size_limit_patched_file_counts_bom() -> None:
    text = _lines(20)
    case = Case(text, bom=True)
    size = len(text.encode("utf-8"))
    limits = GuardLimits(max_changed_lines=60, max_replacement_bytes=8192, max_file_bytes=size + 2)
    # Same length replacement: only the re-attached 3-byte BOM pushes it over the limit.
    assert _rejected(
        _apply(case, start=10, end=10, replacement="value_10 = compute(99)", limits=limits)
    ) == (Code.SIZE_LIMIT)


def test_apply_mismatch_window_digest() -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement="x", digest="0" * 64)) == (
        Code.APPLY_MISMATCH
    )


def test_apply_mismatch_end_beyond_file() -> None:
    # The window claims 25 lines but the file only has 20 (stale window vs re-fetched blob).
    case = Case(_lines(20), finding_line=20, finding_end_line=20, window_start=1, window_end=25)
    assert _rejected(_apply(case, start=20, end=21, replacement="x")) == Code.APPLY_MISMATCH


def test_no_op() -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement="value_10 = compute(10)")) == (
        Code.NO_OP
    )


def test_no_op_with_trailing_newline_in_replacement() -> None:
    case = Case(_lines(20))
    assert _rejected(_apply(case, start=10, end=10, replacement="value_10 = compute(10)\n")) == (
        Code.NO_OP
    )


def test_guard_order_path_mismatch_wins() -> None:
    case = Case(_lines(20), masked=frozenset({3}))
    result = _apply(case, start=1, end=3, replacement="[REDACTED]", path="other.py")
    assert _rejected(result) == Code.PATH_MISMATCH


# --- apply_and_guard: splicing -----------------------------------------------------------------


def test_success_returns_patched_content() -> None:
    case = Case(_lines(20))
    result = _apply(case, start=10, end=11, replacement="a = 1\nb = 2\nc = 3")
    assert isinstance(result, GuardOk)
    expected_lines = case.text.splitlines()
    expected_lines[9:11] = ["a = 1", "b = 2", "c = 3"]
    assert result.patched_text == "\n".join(expected_lines) + "\n"
    assert result.patched_bytes == result.patched_text.encode("utf-8")
    assert (result.edit_start, result.edit_end, result.new_end_line) == (10, 11, 12)


def test_empty_replacement_deletes_lines() -> None:
    case = Case(_lines(20))
    result = _apply(case, start=10, end=11, replacement="")
    assert isinstance(result, GuardOk)
    lines = case.text.splitlines()
    assert result.patched_text.splitlines() == lines[:9] + lines[11:]
    assert result.new_end_line == 9


def test_crlf_line_endings_preserved() -> None:
    text = "".join(f"value_{i} = compute({i})\r\n" for i in range(1, 21))
    case = Case(text)
    result = _apply(case, start=10, end=10, replacement="a = 1\nb = 2")
    assert isinstance(result, GuardOk)
    assert "a = 1\r\nb = 2\r\nvalue_11" in result.patched_text
    assert "\n" not in result.patched_text.replace("\r\n", "")


def test_unterminated_final_line_stays_unterminated() -> None:
    text = _lines(19) + "value_20 = compute(20)"
    case = Case(text, finding_line=20, finding_end_line=20)
    result = _apply(case, start=20, end=20, replacement="a = 1\nb = 2")
    assert isinstance(result, GuardOk)
    assert result.patched_text.endswith("value_19 = compute(19)\na = 1\nb = 2")
    assert result.new_end_line == 21


def test_crlf_unterminated_final_line_uses_file_line_ending() -> None:
    text = "".join(f"v{i} = {i}\r\n" for i in range(1, 20)) + "v20 = 20"
    case = Case(text, finding_line=20, finding_end_line=20)
    result = _apply(case, start=20, end=20, replacement="a = 1\nb = 2")
    assert isinstance(result, GuardOk)
    assert result.patched_text.endswith("v19 = 19\r\na = 1\r\nb = 2")


def test_bom_reattached_in_patched_bytes() -> None:
    case = Case(_lines(20), bom=True)
    result = _apply(case, start=10, end=10, replacement="x = 1")
    assert isinstance(result, GuardOk)
    assert result.patched_bytes.startswith(b"\xef\xbb\xbf")
    assert not result.patched_text.startswith("﻿")
    assert result.patched_bytes[3:] == result.patched_text.encode("utf-8")


def test_real_window_and_proposal_types_satisfy_the_protocols() -> None:
    text = _lines(30) + 'API_KEY = "AKIACANARYTEST000001"\n' + _lines(5)
    window = build_window(
        text,
        finding_line=31,
        finding_end_line=None,
        context_lines=5,
        max_span_lines=40,
        secret_rules=tuple(r for r in default_ruleset() if r.is_secret),
    )
    assert 31 in window.masked_lines
    proposal = RemediationProposal(
        file_path="src/app.py",
        start_line=31,
        end_line=31,
        replacement='API_KEY = os.environ["API_KEY"]',
        explanation="Read the key from the environment.",
    )
    result = apply_and_guard(
        original=DecodedOriginal(text=text, bom=False),
        finding_path="src/app.py",
        finding_line=31,
        finding_end_line=31,
        window=window,
        proposal=proposal,
        limits=LIMITS,
    )
    assert isinstance(result, GuardOk)
    assert "AKIACANARYTEST000001" not in result.patched_text


def test_every_rejected_code_except_schema_invalid_is_covered() -> None:
    covered = {
        Code.PATH_ESCAPE,
        Code.PATH_DENIED,
        Code.BINARY_FILE,
        Code.NON_UTF8,
        Code.SIZE_LIMIT,
        Code.PATH_MISMATCH,
        Code.RANGE_OUTSIDE_WINDOW,
        Code.REDACTED_RANGE,
        Code.REDACTION_PLACEHOLDER,
        Code.APPLY_MISMATCH,
        Code.NO_OP,
    }
    assert covered == REJECTED_REASON_CODES - {Code.SCHEMA_INVALID}
