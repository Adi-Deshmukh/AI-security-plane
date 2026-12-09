"""Platform-built unified diff and digest (plan 04-03, AI-02)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from aiscp.remediation.diff import DiffEmpty, DiffTooLarge, build_unified_diff, diff_sha256

GOLDEN = Path(__file__).parent / "golden" / "simple.diff"
MAX = 65536

ORIGINAL = (
    '"""Application configuration."""\n'
    "import os\n"
    'APP_NAME = "demo"\n'
    "DEBUG = False\n"
    'API_KEY = "AKIACANARYTEST000001"\n'
    "TIMEOUT_SECONDS = 30\n"
    "RETRIES = 3\n"
    'LOG_LEVEL = "INFO"\n'
    "def timeout() -> int:\n"
    "    return TIMEOUT_SECONDS\n"
)
PATCHED = ORIGINAL.replace('"AKIACANARYTEST000001"', 'os.environ["API_KEY"]')


def test_golden_one_line_change_byte_for_byte() -> None:
    # Read in binary so a checkout with altered line endings fails loudly instead of passing.
    # The fixture has no blank context lines, so editors that strip trailing whitespace
    # cannot silently change it.
    golden = GOLDEN.read_bytes()
    assert b"\r" not in golden
    assert golden.count(b"\n") == 11
    diff = build_unified_diff("src/app/config.py", ORIGINAL, PATCHED, max_bytes=MAX)
    assert diff.encode("utf-8") == golden


def test_headers_and_hunk_shape() -> None:
    diff = build_unified_diff("src/app/config.py", ORIGINAL, PATCHED, max_bytes=MAX)
    lines = diff.splitlines()
    assert lines[0] == "--- a/src/app/config.py"
    assert lines[1] == "+++ b/src/app/config.py"
    assert re.fullmatch(r"@@ -\d+,\d+ \+\d+,\d+ @@", lines[2])
    # 3 lines of context either side of the single changed line.
    assert len(lines) == 3 + 3 + 2 + 3


def test_no_newline_at_end_of_file_marker() -> None:
    original = "a\nb\nc"
    patched = "a\nb\nC"
    diff = build_unified_diff("f.txt", original, patched, max_bytes=MAX)
    assert diff.endswith(
        "-c\n\\ No newline at end of file\n+C\n\\ No newline at end of file\n"
    )


def test_adding_final_newline_is_visible() -> None:
    diff = build_unified_diff("f.txt", "a\nb", "a\nb\n", max_bytes=MAX)
    assert diff.endswith("-b\n\\ No newline at end of file\n+b\n")


def test_unterminated_context_line_gets_marker() -> None:
    diff = build_unified_diff("f.txt", "a\nb\nc", "A\nb\nc", max_bytes=MAX)
    assert diff.endswith(" c\n\\ No newline at end of file\n")


def test_crlf_not_leaked_into_diff_text() -> None:
    original = "one\r\ntwo\r\nthree\r\n"
    patched = "one\r\nTWO\r\nthree\r\n"
    diff = build_unified_diff("f.txt", original, patched, max_bytes=MAX)
    assert "\r" not in diff
    assert "-two\n+TWO\n" in diff


def test_identical_display_raises_diff_empty() -> None:
    # A change of line endings only is invisible in the normalised display text.
    with pytest.raises(DiffEmpty):
        build_unified_diff("f.txt", "a\nb\n", "a\r\nb\r\n", max_bytes=MAX)


def test_diff_too_large() -> None:
    original = "".join(f"line {i}\n" for i in range(2000))
    patched = "".join(f"LINE {i}\n" for i in range(2000))
    with pytest.raises(DiffTooLarge):
        build_unified_diff("f.txt", original, patched, max_bytes=1024)


def test_diff_sha256() -> None:
    diff = build_unified_diff("src/app/config.py", ORIGINAL, PATCHED, max_bytes=MAX)
    digest = diff_sha256(diff)
    assert digest == hashlib.sha256(diff.encode("utf-8")).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
