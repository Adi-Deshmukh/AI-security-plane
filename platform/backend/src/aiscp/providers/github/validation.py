"""Strict GitHub repository URL and identifier validation.

Only canonical HTTPS URLs targeting ``github.com`` are accepted so arbitrary hosts,
local-file schemes, SSRF targets, embedded credentials or path traversal are rejected.
"""

import re
from typing import Final
from urllib.parse import urlsplit

from aiscp.providers.base import InvalidCloneUrlError

MAX_CLONE_URL_LENGTH: Final = 512
MAX_FULL_NAME_LENGTH: Final = 200
_SEGMENT_RE: Final = re.compile(r"^[A-Za-z0-9_.-]+$")
_PATH_RE: Final = re.compile(r"^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)/?$")
_FULL_NAME_RE: Final = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


def _check_segment(segment: str, label: str) -> None:
    if not segment or segment in {".", ".."} or ".." in segment:
        raise InvalidCloneUrlError(f"{label} is not valid")
    if not _SEGMENT_RE.fullmatch(segment):
        raise InvalidCloneUrlError(f"{label} contains unsupported characters")


def parse_github_repo_full_name(full_name: str) -> tuple[str, str]:
    """Validate and split ``owner/repo`` into ``(owner, repo)``."""
    trimmed = full_name.strip()
    if not trimmed or len(trimmed) > MAX_FULL_NAME_LENGTH:
        raise InvalidCloneUrlError("Repository name must be between 3 and 200 characters.")
    if any(ch.isspace() or not ch.isprintable() for ch in trimmed):
        raise InvalidCloneUrlError("Repository name must not contain whitespace.")
    match = _FULL_NAME_RE.fullmatch(trimmed)
    if match is None:
        raise InvalidCloneUrlError("Repository name must have the form owner/repository.")
    owner, repo = match.group(1), match.group(2)
    if repo.endswith(".git"):
        raise InvalidCloneUrlError("Repository name must not include a .git suffix.")
    _check_segment(owner, "Repository owner")
    _check_segment(repo, "Repository name")
    return owner, repo


def _parse_github_repo_url(url: str) -> tuple[str, str]:
    trimmed = url.strip()
    if not trimmed or len(trimmed) > MAX_CLONE_URL_LENGTH:
        raise InvalidCloneUrlError(
            f"Clone URL must be non-empty and at most {MAX_CLONE_URL_LENGTH} characters."
        )
    if any(ch.isspace() or not ch.isprintable() for ch in trimmed):
        raise InvalidCloneUrlError("Clone URL must not contain whitespace or control characters.")
    try:
        parts = urlsplit(trimmed)
        port = parts.port
    except ValueError:
        raise InvalidCloneUrlError("Clone URL is not a valid URL.") from None

    if parts.scheme.lower() != "https":
        raise InvalidCloneUrlError("Clone URL must use https.")
    if (parts.hostname or "").lower() != "github.com":
        raise InvalidCloneUrlError("Clone URL host must be github.com.")
    if port is not None:
        raise InvalidCloneUrlError("Clone URL must not specify a custom port.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise InvalidCloneUrlError("Clone URL must not contain credentials.")
    if parts.query or parts.fragment or trimmed.endswith(("?", "#")):
        raise InvalidCloneUrlError("Clone URL must not contain a query string or fragment.")

    match = _PATH_RE.fullmatch(parts.path)
    if match is None:
        raise InvalidCloneUrlError(
            "Clone URL must point to a GitHub repository (https://github.com/owner/repo.git)."
        )
    owner, raw_repo = match.group(1), match.group(2)
    repo = raw_repo[:-4] if raw_repo.endswith(".git") else raw_repo
    _check_segment(owner, "Repository owner")
    _check_segment(repo, "Repository name")
    return owner, repo


def validate_github_clone_url(url: str) -> str:
    """Validate a GitHub HTTPS clone URL and return its canonical ``.git`` form."""
    owner, repo = _parse_github_repo_url(url)
    return f"https://github.com/{owner}/{repo}.git"


def validate_github_html_url(url: str) -> str:
    """Validate a GitHub HTTPS repository web URL and return its canonical form."""
    owner, repo = _parse_github_repo_url(url)
    return f"https://github.com/{owner}/{repo}"


def extract_owner_repo_from_clone_url(url: str) -> tuple[str, str]:
    """Validate a GitHub HTTPS clone URL and return ``(owner, repo)``."""
    return _parse_github_repo_url(url)
