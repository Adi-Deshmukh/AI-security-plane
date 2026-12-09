"""Read exactly one file blob at a finding's commit through the hardened git object path.

Content comes from git objects only (``fetch_commit`` + ``list_tree`` + ``read_blobs``) inside a
disposable :class:`~aiscp.gitsource.workspace.Workspace`: no working tree is ever materialized,
hooks and HOME are isolated by :class:`~aiscp.gitsource.runner.GitRunner`, and the PAT reaches
git only through the runner's environment-header mechanism. Repository code is never executed.

Symlinks (``120000``), submodules (``160000``) and other non-blob entries are returned without
reading their object, so a link target is never followed or sent anywhere; the patch guards
reject those modes. Failures collapse to :class:`SourceUnavailable` with no exception text, and
only the error class is logged.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.gitsource.acquire import LocalRepository, TreeEntry, validate_sha
from aiscp.gitsource.runner import GitCommandError, GitRunner
from aiscp.gitsource.source import CloneSource
from aiscp.gitsource.workspace import Workspace

_log = get_logger(__name__)

_REGULAR_FILE_MODES: Final[frozenset[str]] = frozenset({"100644", "100755"})
_OBJECT_ID_RE: Final = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True, slots=True)
class SourceBlob:
    """One tree entry at the finding commit; ``data`` is empty for non-regular entries."""

    path: str
    mode: str
    object_type: str
    blob_sha: str
    data: bytes = field(default=b"", repr=False)


@dataclass(frozen=True, slots=True)
class SourceUnavailable:
    """The commit, the path or the repository could not be read (no detail is exposed)."""


@dataclass(frozen=True, slots=True)
class SourceTooLarge:
    """The blob is larger than ``max_bytes``; it is never truncated."""


SourceResult = SourceBlob | SourceUnavailable | SourceTooLarge


def _find_entry(entries: list[TreeEntry], file_path: str) -> TreeEntry | None:
    for entry in entries:
        if entry.path == file_path:
            return entry
    return None


def read_finding_blob(
    *,
    settings: Settings,
    source: CloneSource,
    commit_sha: str,
    file_path: str,
    max_bytes: int,
    runner_factory: Callable[..., GitRunner] = GitRunner,
) -> SourceResult:
    """Read ``file_path`` at ``commit_sha`` from git objects only (no working tree).

    Raises ``ValueError`` for a malformed ``commit_sha`` (a caller bug: stored SHAs are
    CHECK-constrained to 40 lowercase hex characters).
    """
    safe_sha = validate_sha(commit_sha)
    timeout = float(settings.git_timeout_seconds)
    with Workspace.create(settings.scan_workdir_root) as ws:
        runner = runner_factory(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        try:
            local = LocalRepository.init(runner, source, ws.repo_dir, timeout=timeout)
            local.fetch_commit(safe_sha, timeout=timeout)
            entry = _find_entry(local.list_tree(safe_sha, timeout=timeout), file_path)
            if entry is None or not _OBJECT_ID_RE.fullmatch(entry.object_id):
                _log.info("remediation.source.unavailable", error_class="PathNotInTree")
                return SourceUnavailable()

            if entry.object_type != "blob" or entry.mode not in _REGULAR_FILE_MODES:
                # Symlink / submodule / unknown mode: never read or follow the object.
                return SourceBlob(
                    path=entry.path,
                    mode=entry.mode,
                    object_type=entry.object_type,
                    blob_sha=entry.object_id,
                )

            reads = list(local.read_blobs([entry], max_bytes=max_bytes, timeout=timeout))
        except GitCommandError as exc:
            _log.info(
                "remediation.source.unavailable",
                error_class=type(exc).__name__,
                git_error_code=exc.code,
            )
            return SourceUnavailable()

    if len(reads) != 1:
        _log.info("remediation.source.unavailable", error_class="UnexpectedBlobCount")
        return SourceUnavailable()
    (blob,) = reads
    if blob.data is None:
        return SourceTooLarge()
    if len(blob.data) != blob.size:
        _log.info("remediation.source.unavailable", error_class="BlobSizeMismatch")
        return SourceUnavailable()
    return SourceBlob(
        path=entry.path,
        mode=entry.mode,
        object_type=entry.object_type,
        blob_sha=entry.object_id,
        data=blob.data,
    )
