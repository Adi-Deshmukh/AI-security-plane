"""Redacted remediation context window (plan 04-02, AI-01)."""

from __future__ import annotations

import hashlib

import pytest

from aiscp.core.redaction import REDACTED
from aiscp.remediation.window import PromptWindow, WindowError, build_window
from aiscp.scanner.engine import MAX_LINE_CHARS
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Rule

SECRET_RULES: tuple[Rule, ...] = tuple(r for r in default_ruleset() if r.is_secret)
CANARY_AWS = "AKIACANARYTEST000001"


def _file(n: int) -> list[str]:
    return [f"value_{i} = compute({i})" for i in range(1, n + 1)]


def _build(
    text: str,
    line: int,
    end_line: int | None = None,
    *,
    context: int = 20,
    max_span: int = 40,
) -> PromptWindow:
    return build_window(
        text,
        finding_line=line,
        finding_end_line=end_line,
        context_lines=context,
        max_span_lines=max_span,
        secret_rules=SECRET_RULES,
    )


def test_window_bounds_and_numbering_match_splitlines() -> None:
    lines = _file(100)
    text = "\n".join(lines) + "\n"
    w = _build(text, 50)
    assert (w.start_line, w.end_line) == (30, 70)
    assert (w.finding_line, w.finding_end_line) == (50, 50)
    assert w.total_lines == 100
    assert len(w.lines) == 41
    raw = text.splitlines()
    for offset, masked in enumerate(w.lines):
        assert masked == raw[w.start_line - 1 + offset]
    assert w.lines[0] == "value_30 = compute(30)"
    assert w.masked_lines == frozenset()


def test_window_clamped_at_file_start() -> None:
    w = _build("\n".join(_file(100)), 3)
    assert w.start_line == 1
    assert w.end_line == 23
    assert w.lines[0] == "value_1 = compute(1)"


def test_window_clamped_at_file_end() -> None:
    w = _build("\n".join(_file(100)), 100)
    assert (w.start_line, w.end_line) == (80, 100)
    assert w.lines[-1] == "value_100 = compute(100)"


def test_end_line_none_is_finding_line() -> None:
    w = _build("\n".join(_file(100)), 50, None, context=5)
    assert w.finding_end_line == 50
    assert (w.start_line, w.end_line) == (45, 55)


def test_multi_line_finding_extends_window() -> None:
    w = _build("\n".join(_file(100)), 50, 55, context=5)
    assert (w.start_line, w.end_line) == (45, 60)


def test_pem_block_starting_above_window_is_redacted() -> None:
    lines = _file(100)
    lines[9] = "-----BEGIN RSA PRIVATE KEY-----"
    for i in range(10, 39):
        lines[i] = "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gunVTLw"
    lines[39] = "-----END RSA PRIVATE KEY-----"
    w = _build("\n".join(lines), 45)
    assert w.start_line == 25
    for n in range(25, 41):
        assert w.lines[n - w.start_line] == REDACTED
        assert n in w.masked_lines
    assert w.lines[41 - w.start_line] == "value_41 = compute(41)"
    assert 41 not in w.masked_lines
    assert not any("MIIE" in line for line in w.lines)


def test_inline_secret_line_is_redacted() -> None:
    lines = _file(100)
    lines[49] = f'aws_key = "{CANARY_AWS}"'
    w = _build("\n".join(lines), 50)
    assert w.lines[50 - w.start_line] == REDACTED
    assert 50 in w.masked_lines
    assert not any(CANARY_AWS in line for line in w.lines)
    # The unmasked copy is kept for the worker (patch application) only.
    assert CANARY_AWS in w.original_lines[50 - w.start_line]


def test_original_lines_not_in_repr() -> None:
    lines = _file(100)
    lines[49] = f'aws_key = "{CANARY_AWS}"'
    w = _build("\n".join(lines), 50)
    assert CANARY_AWS not in repr(w)
    assert CANARY_AWS not in str(w)


def test_long_line_listed_as_masked() -> None:
    lines = _file(100)
    lines[54] = "x = '" + "a" * (MAX_LINE_CHARS + 100) + "'"
    w = _build("\n".join(lines), 50)
    assert 55 in w.masked_lines
    assert w.lines[55 - w.start_line].endswith("[TRUNCATED]")
    assert len(w.lines[55 - w.start_line]) < len(lines[54])


def test_finding_line_out_of_range() -> None:
    with pytest.raises(WindowError) as exc:
        _build("\n".join(_file(10)), 11)
    assert exc.value.code == "finding_line_out_of_range"


def test_finding_line_zero_out_of_range() -> None:
    with pytest.raises(WindowError) as exc:
        _build("\n".join(_file(10)), 0)
    assert exc.value.code == "finding_line_out_of_range"


def test_finding_end_line_out_of_range() -> None:
    with pytest.raises(WindowError) as exc:
        _build("\n".join(_file(10)), 5, 11)
    assert exc.value.code == "finding_line_out_of_range"


def test_finding_end_before_start_out_of_range() -> None:
    with pytest.raises(WindowError) as exc:
        _build("\n".join(_file(10)), 5, 4)
    assert exc.value.code == "finding_line_out_of_range"


def test_empty_file_out_of_range() -> None:
    with pytest.raises(WindowError) as exc:
        _build("", 1)
    assert exc.value.code == "finding_line_out_of_range"


def test_finding_span_too_large() -> None:
    with pytest.raises(WindowError) as exc:
        _build("\n".join(_file(100)), 10, 60, max_span=40)
    assert exc.value.code == "finding_span_too_large"


def test_finding_span_at_limit_is_allowed() -> None:
    w = _build("\n".join(_file(100)), 10, 49, max_span=40, context=0)
    assert (w.start_line, w.end_line) == (10, 49)


def test_crlf_numbering_equals_lf() -> None:
    lines = _file(60)
    lf = _build("\n".join(lines) + "\n", 30)
    crlf = _build("\r\n".join(lines) + "\r\n", 30)
    assert (lf.start_line, lf.end_line) == (crlf.start_line, crlf.end_line)
    assert lf.lines == crlf.lines
    assert lf.window_sha256 == crlf.window_sha256


def test_window_sha256_is_of_original_lines_and_stable() -> None:
    lines = _file(100)
    lines[49] = f'aws_key = "{CANARY_AWS}"'
    text = "\n".join(lines)
    a = _build(text, 50)
    b = _build(text, 50)
    expected = hashlib.sha256("\n".join(lines[29:70]).encode("utf-8")).hexdigest()
    assert a.window_sha256 == expected
    assert a.window_sha256 == b.window_sha256


def test_window_error_is_value_error() -> None:
    assert issubclass(WindowError, ValueError)
