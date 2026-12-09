"""Git object acquisition without checking out a working tree."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from aiscp.gitsource.runner import GitCommandError, GitRunner
from aiscp.gitsource.source import CloneSource

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_FORBIDDEN_BRANCH_CHARS_RE = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


@dataclass(frozen=True, slots=True)
class TreeEntry:
    """Single entry from ``git ls-tree -r -z --full-tree``."""

    path: str
    mode: str
    object_type: str
    object_id: str


@dataclass(frozen=True, slots=True)
class ChangeSet:
    """Added/modified and deleted paths between two commits."""

    added_or_modified: tuple[str, ...]
    deleted: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BlobRead:
    """Blob bytes (or None when larger than ``max_bytes``) and true byte size."""

    path: str
    data: bytes | None
    size: int


def validate_sha(sha: str) -> str:
    """Validate a lowercase 40-hex Git commit SHA."""
    if not _SHA_RE.fullmatch(sha):
        raise ValueError("Invalid commit SHA: expected 40 lowercase hex characters.")
    return sha


COMMIT_SUBJECT_MAX = 200


def sanitize_commit_subject(raw: str) -> str | None:
    """First line only, control/format characters removed, whitespace collapsed, capped."""
    first = raw.split("\n", 1)[0]
    cleaned = "".join(
        " " if ch.isspace() else ch
        for ch in first
        if ch.isspace() or unicodedata.category(ch)[0] != "C"
    )
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return None
    if len(cleaned) > COMMIT_SUBJECT_MAX:
        cleaned = cleaned[: COMMIT_SUBJECT_MAX - 1].rstrip() + "…"
    return cleaned


def validate_branch_name(name: str) -> str:
    """Validate a branch name against git check-ref-format safety rules."""
    if (
        not name
        or len(name) > 255
        or name.startswith("-")
        or name.startswith("/")
        or name.endswith("/")
        or name.endswith(".")
        or name.endswith(".lock")
        or ".." in name
        or "//" in name
        or "@{" in name
        or name == "@"
        or _FORBIDDEN_BRANCH_CHARS_RE.search(name) is not None
    ):
        raise ValueError("Invalid branch name.")
    for component in name.split("/"):
        if not component or component.startswith(".") or component.endswith(".lock"):
            raise ValueError("Invalid branch name component.")
    return name


def resolve_branch_head(
    runner: GitRunner,
    source: CloneSource,
    branch: str,
    *,
    cwd: Path,
    timeout: float,
) -> str:
    """Return the exact 40-hex commit SHA at the head of ``branch`` on ``source``."""
    safe_branch = validate_branch_name(branch)
    ref = f"refs/heads/{safe_branch}"
    res = runner.run(
        ["ls-remote", "--heads", "--", source.url, ref],
        cwd=cwd,
        source=source,
        timeout=timeout,
    )
    matches: list[str] = []
    for line in res.stdout.decode("utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].strip() == ref:
            candidate = parts[0].strip()
            if _SHA_RE.fullmatch(candidate):
                matches.append(candidate)
    if len(matches) != 1:
        raise GitCommandError("git_not_found", detail=f"Branch head not resolved: {ref}")
    return matches[0]


def _decode_git_path(raw: bytes) -> str:
    return raw.decode("utf-8", errors="surrogateescape")


def _parse_batch_check(
    stdout: bytes,
    entries: Sequence[TreeEntry],
) -> list[int]:
    lines = stdout.splitlines()
    if len(lines) != len(entries):
        raise GitCommandError(
            "git_failed",
            detail=f"Unexpected cat-file --batch-check count: {len(lines)} != {len(entries)}",
        )
    sizes: list[int] = []
    for entry, raw_line in zip(entries, lines, strict=True):
        line = raw_line.decode("ascii", errors="replace")
        parts = line.split(" ")
        if len(parts) != 3 or parts[0] != entry.object_id or parts[1] != "blob":
            raise GitCommandError(
                "git_failed",
                detail=f"Unexpected cat-file --batch-check record: {line[:120]}",
            )
        try:
            size = int(parts[2])
        except ValueError as exc:
            raise GitCommandError("git_failed", detail="Non-integer blob size from git") from exc
        if size < 0:
            raise GitCommandError("git_failed", detail="Negative blob size from git")
        sizes.append(size)
    return sizes


def _parse_batch_stream(
    stdout: bytes,
    readable: Sequence[tuple[int, TreeEntry, int]],
) -> dict[int, bytes]:
    results: dict[int, bytes] = {}
    pos = 0
    total = len(stdout)
    for idx, entry, expected_size in readable:
        nl = stdout.find(b"\n", pos)
        if nl < 0:
            raise GitCommandError("git_failed", detail="Truncated cat-file --batch header")
        header = stdout[pos:nl].decode("ascii", errors="replace")
        parts = header.split(" ")
        if len(parts) != 3 or parts[0] != entry.object_id or parts[1] != "blob":
            raise GitCommandError(
                "git_failed",
                detail=f"Unexpected cat-file --batch header: {header[:120]}",
            )
        try:
            actual_size = int(parts[2])
        except ValueError as exc:
            raise GitCommandError("git_failed", detail="Invalid blob size in batch header") from exc
        if actual_size != expected_size:
            raise GitCommandError("git_failed", detail="Mismatched blob size in batch stream")
        payload_start = nl + 1
        payload_end = payload_start + actual_size
        if payload_end + 1 > total or stdout[payload_end : payload_end + 1] != b"\n":
            raise GitCommandError("git_failed", detail="Truncated blob payload in cat-file stream")
        results[idx] = stdout[payload_start:payload_end]
        pos = payload_end + 1
    if pos != total:
        raise GitCommandError("git_failed", detail="Trailing bytes in cat-file --batch stream")
    return results


class LocalRepository:
    """Bare local git object store cloned into a disposable workspace."""

    def __init__(self, *, runner: GitRunner, source: CloneSource, repo_dir: Path) -> None:
        self._runner = runner
        self.source = source
        self.repo_dir = repo_dir
        self.partial_clone = False

    @classmethod
    def init(
        cls,
        runner: GitRunner,
        source: CloneSource,
        repo_dir: Path,
        *,
        timeout: float = 30.0,
    ) -> LocalRepository:
        """Initialize an empty git repository configured with ``origin`` (no credentials)."""
        runner.run(["init", "-q"], cwd=repo_dir, source=None, timeout=timeout)
        runner.run(
            ["remote", "add", "origin", "--", source.url],
            cwd=repo_dir,
            source=None,
            timeout=timeout,
        )
        return cls(runner=runner, source=source, repo_dir=repo_dir)

    def _refspec(self, branch: str) -> str:
        safe = validate_branch_name(branch)
        return f"refs/heads/{safe}:refs/remotes/origin/{safe}"

    def _branch_tip(self, branch: str, *, timeout: float) -> str | None:
        safe = validate_branch_name(branch)
        res = self._runner.run(
            ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{safe}"],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
            ok_exit_codes=(0, 1),
        )
        if res.exit_code != 0:
            return None
        candidate = res.stdout.decode("ascii", errors="replace").strip()
        return candidate if _SHA_RE.fullmatch(candidate) else None

    def fetch_commit(self, sha: str, *, timeout: float) -> None:
        """Fetch an exact commit SHA at depth 1."""
        safe_sha = validate_sha(sha)
        try:
            self._runner.run(
                ["fetch", "--no-tags", "--depth=1", "origin", "--", safe_sha],
                cwd=self.repo_dir,
                source=self.source,
                timeout=timeout,
            )
        except GitCommandError as exc:
            if exc.code in ("git_auth", "git_timeout"):
                raise
            raise GitCommandError("commit_not_found", detail=exc.detail) from exc

    def fetch_for_full(self, branch: str, sha: str, *, timeout: float) -> None:
        """Fetch pinned commit ``sha`` (via branch tip depth-1, plus direct fetch if needed)."""
        safe_branch = validate_branch_name(branch)
        safe_sha = validate_sha(sha)
        self._runner.run(
            ["fetch", "--no-tags", "--depth=1", "origin", "--", self._refspec(safe_branch)],
            cwd=self.repo_dir,
            source=self.source,
            timeout=timeout,
        )
        if self._branch_tip(safe_branch, timeout=timeout) != safe_sha and not self.has_commit(
            safe_sha, timeout=timeout
        ):
            self.fetch_commit(safe_sha, timeout=timeout)
        if not self.has_commit(safe_sha, timeout=timeout):
            raise GitCommandError("commit_not_found", detail=f"Commit unavailable: {safe_sha}")

    def fetch_for_incremental(self, branch: str, *, timeout: float) -> None:
        """Fetch branch commit graph cleanly with blobless filter when supported."""
        refspec = self._refspec(branch)
        try:
            res = self._runner.run(
                ["fetch", "--no-tags", "--filter=blob:none", "origin", "--", refspec],
                cwd=self.repo_dir,
                source=self.source,
                timeout=timeout,
            )
            if "filtering not recognized" in res.stderr.lower():
                self.partial_clone = False
            else:
                self.partial_clone = True
        except GitCommandError as exc:
            if exc.code != "git_failed":
                raise
            # Server rejected --filter=blob:none; fall back to full fetch.
            self._runner.run(
                ["fetch", "--no-tags", "origin", "--", refspec],
                cwd=self.repo_dir,
                source=self.source,
                timeout=timeout,
            )
            self.partial_clone = False

    def has_commit(self, sha: str, *, timeout: float = 10.0) -> bool:
        """Return True iff ``sha`` resolves to a commit object locally."""
        safe_sha = validate_sha(sha)
        res = self._runner.run(
            ["rev-parse", "--verify", "--quiet", f"{safe_sha}^{{commit}}"],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
            ok_exit_codes=(0, 1),
        )
        return res.exit_code == 0

    def commit_subject(self, sha: str, *, timeout: float = 10.0) -> str | None:
        """The commit's subject line, made safe to display; None when it cannot be read.

        The text is untrusted repository content: control characters are dropped and the
        result is capped at ``COMMIT_SUBJECT_MAX`` characters. It is only ever shown as text.
        """
        safe_sha = validate_sha(sha)
        res = self._runner.run(
            ["show", "-s", "--no-show-signature", "--format=%s", safe_sha],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
            ok_exit_codes=(0, 128),
        )
        if res.exit_code != 0:
            return None
        return sanitize_commit_subject(res.stdout.decode("utf-8", errors="replace"))

    def is_ancestor(self, before: str, after: str, *, timeout: float = 10.0) -> bool:
        """Return True iff commit ``before`` is an ancestor of ``after``."""
        safe_before = validate_sha(before)
        safe_after = validate_sha(after)
        res = self._runner.run(
            ["merge-base", "--is-ancestor", safe_before, safe_after],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
            ok_exit_codes=(0, 1),
        )
        return res.exit_code == 0

    def list_tree(self, sha: str, *, timeout: float = 30.0) -> list[TreeEntry]:
        """List all tree entries at commit ``sha`` without checking out files."""
        safe_sha = validate_sha(sha)
        res = self._runner.run(
            ["ls-tree", "-r", "-z", "--full-tree", safe_sha],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
        )
        entries: list[TreeEntry] = []
        for record in res.stdout.split(b"\x00"):
            if not record:
                continue
            tab_idx = record.find(b"\t")
            if tab_idx < 0:
                raise GitCommandError("git_failed", detail="Malformed ls-tree record.")
            meta = record[:tab_idx].decode("ascii", errors="strict")
            path_str = _decode_git_path(record[tab_idx + 1 :])
            parts = meta.split(" ")
            if len(parts) != 3:
                raise GitCommandError("git_failed", detail="Malformed ls-tree metadata.")
            entries.append(
                TreeEntry(
                    path=path_str,
                    mode=parts[0],
                    object_type=parts[1],
                    object_id=parts[2],
                )
            )
        return entries

    def changed_files(self, before: str, after: str, *, timeout: float = 30.0) -> ChangeSet:
        """Return exact added/modified and deleted paths between ``before`` and ``after``."""
        safe_before = validate_sha(before)
        safe_after = validate_sha(after)
        res = self._runner.run(
            [
                "diff",
                "--name-status",
                "-z",
                "--no-renames",
                "--no-ext-diff",
                "--no-textconv",
                safe_before,
                safe_after,
            ],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
        )
        tokens = res.stdout.split(b"\x00")
        added_or_modified: list[str] = []
        deleted: list[str] = []
        idx = 0
        while idx < len(tokens):
            raw_status = tokens[idx]
            idx += 1
            if not raw_status:
                continue
            if idx >= len(tokens):
                raise GitCommandError("git_failed", detail="Truncated diff --name-status output.")
            status = raw_status.decode("ascii", errors="replace")
            path = _decode_git_path(tokens[idx])
            idx += 1
            if status in ("A", "M", "T"):
                added_or_modified.append(path)
            elif status == "D":
                deleted.append(path)
            else:
                raise GitCommandError("git_failed", detail=f"Unsupported diff status: {status}")
        return ChangeSet(
            added_or_modified=tuple(added_or_modified),
            deleted=tuple(deleted),
        )

    def read_blobs(
        self,
        entries: Sequence[TreeEntry],
        *,
        max_bytes: int,
        timeout: float = 60.0,
    ) -> Iterator[BlobRead]:
        """Yield blob contents strictly via object framing; large blobs return ``data=None``."""
        if not entries:
            return
        batch_input = "\n".join(entry.object_id for entry in entries).encode("ascii") + b"\n"
        check_res = self._runner.run(
            ["cat-file", "--batch-check"],
            cwd=self.repo_dir,
            source=self.source if self.partial_clone else None,
            timeout=timeout,
            stdin=batch_input,
        )
        sizes = _parse_batch_check(check_res.stdout, entries)

        readable: list[tuple[int, TreeEntry, int]] = [
            (idx, entry, size)
            for idx, (entry, size) in enumerate(zip(entries, sizes, strict=True))
            if size <= max_bytes
        ]

        blobs_by_idx: dict[int, bytes] = {}
        if readable:
            read_input = (
                "\n".join(entry.object_id for _, entry, _ in readable).encode("ascii") + b"\n"
            )
            batch_res = self._runner.run(
                ["cat-file", "--batch"],
                cwd=self.repo_dir,
                source=self.source if self.partial_clone else None,
                timeout=timeout,
                stdin=read_input,
            )
            blobs_by_idx = _parse_batch_stream(batch_res.stdout, readable)

        for idx, (entry, size) in enumerate(zip(entries, sizes, strict=True)):
            yield BlobRead(
                path=entry.path,
                data=blobs_by_idx.get(idx),
                size=size,
            )

    def repository_size_bytes(self, *, timeout: float = 10.0) -> int:
        """Estimate unpacked + packfile size on disk in bytes via ``count-objects -v``."""
        res = self._runner.run(
            ["count-objects", "-v"],
            cwd=self.repo_dir,
            source=None,
            timeout=timeout,
        )
        size_kib = 0
        size_pack_kib = 0
        for line in res.stdout.decode("ascii", errors="replace").splitlines():
            if line.startswith("size:"):
                size_kib = int(line.split(":", 1)[1].strip())
            elif line.startswith("size-pack:"):
                size_pack_kib = int(line.split(":", 1)[1].strip())
        return (size_kib + size_pack_kib) * 1024
