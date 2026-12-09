"""Untrusted (LLM-authored) text in the Markdown report is neutralized (review WR-08)."""

from __future__ import annotations

import pytest

from aiscp.scans.report import _escape_md_text


@pytest.mark.parametrize(
    ("raw", "forbidden"),
    [
        ("[Click to fix](https://evil.example/x)", ["](", "https://"]),
        ("![](https://tracker.example/?id=1)", ["![", "](", "https://"]),
        ("<img src=x onerror=alert(1)>", ["<img", ">"]),
        ("<https://evil.example>", ["<https", "https://"]),
        ("visit www.evil.example now", ["www.evil"]),
        ("**bold** _it_ `code` # head ~~strike~~", ["**bold**", "`code`", "~~strike"]),
        ("javascript:alert(1)", ["javascript:"]),
        ("line1\nline2 | cell", ["\n", " | "]),
    ],
)
def test_untrusted_text_is_neutralized(raw: str, forbidden: list[str]) -> None:
    escaped = _escape_md_text(raw)
    for token in forbidden:
        assert token not in escaped


def test_plain_text_stays_readable() -> None:
    assert _escape_md_text("Use parameterized queries") == "Use parameterized queries"
    assert _escape_md_text("call eval()") == "call eval\\(\\)"
