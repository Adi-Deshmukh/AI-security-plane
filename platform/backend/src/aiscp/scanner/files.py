"""Repository file path safety, glob exclusions, blob decoding and rule filtering."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final

from aiscp.scanner.types import (
    SEVERITY_ORDER,
    Rule,
    SeverityName,
    SkipReason,
)

MAX_REPO_PATH_LENGTH: Final = 1024
_BINARY_SNIFF_BYTES: Final = 8192
_UTF8_BOM: Final = b"\xef\xbb\xbf"


class InvalidRepoPath(ValueError):
    """A git tree path failed safety validation."""


@dataclass(frozen=True, slots=True)
class DecodedText:
    text: str


@dataclass(frozen=True, slots=True)
class Skipped:
    reason: SkipReason


def validate_repo_path(path: str) -> str:
    """Validate an untrusted repository POSIX path without touching the local filesystem."""
    if not path or len(path) > MAX_REPO_PATH_LENGTH:
        raise InvalidRepoPath("Repository path is empty or too long.")
    if "\\" in path or "\x00" in path:
        raise InvalidRepoPath("Repository path contains disallowed characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        raise InvalidRepoPath("Repository path contains control characters.")
    if path.startswith("/") or path.endswith("/"):
        raise InvalidRepoPath("Repository path must be a relative file path.")
    if len(path) >= 2 and path[1] == ":" and path[0].isalpha():
        raise InvalidRepoPath("Repository path must not include a drive letter.")
    segments = path.split("/")
    if any(seg in {"", ".", ".."} for seg in segments):
        raise InvalidRepoPath("Repository path contains an invalid segment.")
    return path


def is_excluded(path: str, globs: Sequence[str]) -> bool:
    """Return True if ``path`` matches any configured exclusion glob."""
    if not globs:
        return False
    posix_path = PurePosixPath(path)
    basename = posix_path.name
    for raw_glob in globs:
        pattern = raw_glob.strip()
        if not pattern:
            continue
        if posix_path.full_match(pattern):
            return True
        if "/" not in pattern and PurePosixPath(basename).full_match(pattern):
            return True
    return False


def decode_blob(data: bytes, *, max_bytes: int) -> DecodedText | Skipped:
    """Check size, binary bytes and UTF-8 validity before decoding a git blob."""
    if len(data) > max_bytes:
        return Skipped("too_large")
    if b"\x00" in data[:_BINARY_SNIFF_BYTES]:
        return Skipped("binary")
    payload = data[len(_UTF8_BOM) :] if data.startswith(_UTF8_BOM) else data
    try:
        return DecodedText(payload.decode("utf-8"))
    except UnicodeDecodeError:
        return Skipped("not_utf8")


def select_rules(
    rules: Sequence[Rule],
    *,
    min_severity: SeverityName,
    enabled_categories: Collection[str],
) -> tuple[Rule, ...]:
    """Filter rules by configured minimum severity and enabled preference categories."""
    if not enabled_categories:
        return ()
    min_rank = SEVERITY_ORDER.index(min_severity)
    allowed_cats = set(enabled_categories)
    return tuple(
        rule
        for rule in rules
        if SEVERITY_ORDER.index(rule.severity) >= min_rank
        and rule.preference_category in allowed_cats
    )
