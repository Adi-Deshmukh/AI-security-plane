"""Integration tests for reading one blob at a finding's commit via the hardened git path."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from aiscp.core.config import Settings, load_settings
from aiscp.gitsource.runner import GitResult, GitRunner
from aiscp.gitsource.source import CloneSource
from aiscp.remediation.source import (
    SourceBlob,
    SourceTooLarge,
    SourceUnavailable,
    read_finding_blob,
)
from tests.unit.gitsource.conftest import _run_git, make_repo

SETTINGS_PY = b'DEBUG = True\nSECRET_KEY = "not-a-real-key"\n'
BIG_PY = b"x = 1\n" * 50


def _git_env(bare: Path, index_file: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"}
    }
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_DIR": str(bare),
            "GIT_INDEX_FILE": str(index_file),
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_AUTHOR_EMAIL": "author@example.invalid",
            "GIT_COMMITTER_NAME": "Test Committer",
            "GIT_COMMITTER_EMAIL": "committer@example.invalid",
            "GIT_AUTHOR_DATE": "2026-01-02T00:00:00Z",
            "GIT_COMMITTER_DATE": "2026-01-02T00:00:00Z",
        }
    )
    return env


def _add_symlink_commit(tmp_path: Path, bare: Path, link_path: str, target: str) -> str:
    """Commit a symlink entry (mode 120000) on top of ``main`` using plumbing only."""
    index_file = tmp_path / "symlink.index"
    env = _git_env(bare, index_file)
    target_file = tmp_path / "symlink-target.txt"
    target_file.write_bytes(target.encode())
    blob = _run_git(["hash-object", "-w", str(target_file)], cwd=bare, env=env)
    _run_git(["read-tree", "refs/heads/main"], cwd=bare, env=env)
    _run_git(
        ["update-index", "--add", "--cacheinfo", f"120000,{blob},{link_path}"],
        cwd=bare,
        env=env,
    )
    tree = _run_git(["write-tree"], cwd=bare, env=env)
    commit = _run_git(
        ["commit-tree", tree, "-p", "refs/heads/main", "-m", "add symlink"], cwd=bare, env=env
    )
    _run_git(["update-ref", "refs/heads/main", commit], cwd=bare, env=env)
    return commit


class SpyRunner(GitRunner):
    """Real GitRunner that records argv and the repo_dir contents after every command."""

    calls: list[list[str]]
    snapshots: list[set[str]]

    def __init__(self, *, hooks_dir: Path, home_dir: Path) -> None:
        super().__init__(hooks_dir=hooks_dir, home_dir=home_dir)
        self.calls = []
        self.snapshots = []
        SpyRunner.instances.append(self)

    instances: list[SpyRunner] = []  # noqa: RUF012 - test-only registry

    def run(self, args: Any, **kwargs: Any) -> GitResult:
        self.calls.append(list(args))
        try:
            return super().run(args, **kwargs)
        finally:
            cwd = kwargs["cwd"]
            self.snapshots.append({p.name for p in Path(cwd).iterdir()})


@pytest.fixture
def settings(valid_env: dict[str, str], test_database_url: str, tmp_path: Path) -> Settings:
    (tmp_path / "workdirs").mkdir(parents=True, exist_ok=True)
    return load_settings(database_url=test_database_url, scan_workdir_root=tmp_path / "workdirs")


@pytest.fixture
def fixture_repo(tmp_path: Path) -> tuple[CloneSource, str, str]:
    """Bare repo: commit 1 has app/settings.py + big.py; commit 2 adds symlink link.py."""
    bare, shas = make_repo(tmp_path, [{"app/settings.py": SETTINGS_PY, "big.py": BIG_PY}])
    link_commit = _add_symlink_commit(tmp_path, bare, "link.py", "../../etc/passwd")
    return CloneSource.local_fixture(bare), shas[0], link_commit


def test_reads_blob_bytes_mode_and_sha(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, sha, _ = fixture_repo
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=sha,
        file_path="app/settings.py",
        max_bytes=1_000_000,
    )
    assert isinstance(result, SourceBlob)
    assert result.path == "app/settings.py"
    assert result.mode == "100644"
    assert result.object_type == "blob"
    assert len(result.blob_sha) == 40
    assert all(c in "0123456789abcdef" for c in result.blob_sha)
    assert result.data == SETTINGS_PY
    # Bytes never show up in repr (logs, tracebacks).
    assert "SECRET_KEY" not in repr(result)


def test_blob_sha_matches_tree_entry(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str], tmp_path: Path
) -> None:
    source, sha, _ = fixture_repo
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=sha,
        file_path="app/settings.py",
        max_bytes=1_000_000,
    )
    assert isinstance(result, SourceBlob)
    bare = tmp_path / "origin.git"
    env = _git_env(bare, tmp_path / "unused.index")
    expected = _run_git(["rev-parse", f"{sha}:app/settings.py"], cwd=bare, env=env)
    assert result.blob_sha == expected


def test_missing_path_is_unavailable(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, sha, _ = fixture_repo
    for path in ("app/missing.py", "app", "APP/settings.py", "./app/settings.py"):
        result = read_finding_blob(
            settings=settings, source=source, commit_sha=sha, file_path=path, max_bytes=1_000_000
        )
        assert isinstance(result, SourceUnavailable), path


def test_symlink_is_returned_without_reading_data(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, _, link_sha = fixture_repo
    SpyRunner.instances.clear()
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=link_sha,
        file_path="link.py",
        max_bytes=1_000_000,
        runner_factory=SpyRunner,
    )
    assert isinstance(result, SourceBlob)
    assert result.mode == "120000"
    assert result.data == b""
    (spy,) = SpyRunner.instances
    assert not any(call[:1] == ["cat-file"] for call in spy.calls)


def test_unknown_commit_is_unavailable_without_detail(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, _, _ = fixture_repo
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha="b" * 40,
        file_path="app/settings.py",
        max_bytes=1_000_000,
    )
    assert result == SourceUnavailable()
    assert repr(result) == "SourceUnavailable()"


def test_bad_source_is_unavailable(settings: Settings, tmp_path: Path) -> None:
    missing = tmp_path / "nope.git"
    missing.mkdir()
    result = read_finding_blob(
        settings=settings,
        source=CloneSource.local_fixture(missing),
        commit_sha="c" * 40,
        file_path="app/settings.py",
        max_bytes=1_000_000,
    )
    assert isinstance(result, SourceUnavailable)


def test_invalid_commit_sha_is_rejected(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, _, _ = fixture_repo
    with pytest.raises(ValueError, match="Invalid commit SHA"):
        read_finding_blob(
            settings=settings,
            source=source,
            commit_sha="--upload-pack=evil",
            file_path="app/settings.py",
            max_bytes=1_000_000,
        )


def test_oversize_blob_is_too_large_not_truncated(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, sha, _ = fixture_repo
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=sha,
        file_path="big.py",
        max_bytes=len(BIG_PY) - 1,
    )
    assert result == SourceTooLarge()

    exact = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=sha,
        file_path="big.py",
        max_bytes=len(BIG_PY),
    )
    assert isinstance(exact, SourceBlob)
    assert exact.data == BIG_PY


def test_no_working_tree_checkout(
    settings: Settings, fixture_repo: tuple[CloneSource, str, str]
) -> None:
    source, sha, _ = fixture_repo
    SpyRunner.instances.clear()
    result = read_finding_blob(
        settings=settings,
        source=source,
        commit_sha=sha,
        file_path="app/settings.py",
        max_bytes=1_000_000,
        runner_factory=SpyRunner,
    )
    assert isinstance(result, SourceBlob)
    (spy,) = SpyRunner.instances
    verbs = {call[0] for call in spy.calls}
    assert verbs <= {"init", "remote", "fetch", "ls-tree", "cat-file"}
    assert {"checkout", "switch", "restore", "reset", "read-tree", "worktree"}.isdisjoint(verbs)
    # After every git command the repo dir holds only the object store.
    assert spy.snapshots
    assert all(snapshot == {".git"} for snapshot in spy.snapshots)
    # The workspace is disposed afterwards.
    assert list((settings.scan_workdir_root or Path()).iterdir()) == []
