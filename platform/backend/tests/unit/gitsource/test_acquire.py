"""Unit tests for repository acquisition operations in aiscp.gitsource.acquire."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from aiscp.gitsource.acquire import (
    LocalRepository,
    resolve_branch_head,
    sanitize_commit_subject,
    validate_branch_name,
)
from aiscp.gitsource.runner import GitCommandError, GitRunner
from aiscp.gitsource.source import CloneSource
from aiscp.gitsource.workspace import Workspace
from tests.unit.gitsource.conftest import _require_git, _run_git, make_repo


@pytest.mark.parametrize(
    "bad_branch",
    [
        "",
        "-leading",
        "a..b",
        "has space",
        "ref.lock",
        "feat/@{1}",
        "feat/x.lock/bar",
        "x" * 256,
        "a\x00b",
        "a~b",
        "a:b",
    ],
)
def test_validate_branch_name_rejects_unsafe_names(bad_branch: str) -> None:
    with pytest.raises(ValueError, match="branch"):
        validate_branch_name(bad_branch)


def test_resolve_branch_head_and_unknown_branch(tmp_path: Path) -> None:
    bare, shas = make_repo(tmp_path, [{"a.py": "x = 1\n"}, {"a.py": "x = 2\n"}])
    source = CloneSource.local_fixture(bare)
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        assert resolve_branch_head(runner, source, "main", cwd=ws.repo_dir, timeout=10.0) == shas[1]
        with pytest.raises(GitCommandError) as exc_info:
            resolve_branch_head(runner, source, "no-such-branch", cwd=ws.repo_dir, timeout=10.0)
        assert exc_info.value.code == "git_not_found"


def test_fetch_for_full_pins_older_sha_and_rejects_unknown_sha(tmp_path: Path) -> None:
    bare, shas = make_repo(
        tmp_path,
        [
            {"app.py": "v1\n"},
            {"app.py": "v2\n"},
            {"app.py": "v3\n"},
        ],
    )
    source = CloneSource.local_fixture(bare)
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_full("main", shas[0], timeout=15.0)
        assert repo.has_commit(shas[0]) is True

        entries = repo.list_tree(shas[0])
        assert [e.path for e in entries] == ["app.py"]
        blobs = list(repo.read_blobs(entries, max_bytes=1024))
        assert len(blobs) == 1
        assert blobs[0].data == b"v1\n"

        # Workspace never checks out working tree files besides .git
        repo_children = {p.name for p in ws.repo_dir.iterdir()}
        assert repo_children == {".git"}
        assert repo.repository_size_bytes() >= 0

        missing_sha = "0" * 40
        with pytest.raises(GitCommandError) as exc_info:
            repo.fetch_for_full("main", missing_sha, timeout=10.0)
        assert exc_info.value.code == "commit_not_found"


def test_list_tree_and_read_blobs_modes_utf8_and_size_limit(tmp_path: Path) -> None:
    work_dir = tmp_path / "special_work"
    bare_dir = tmp_path / "special.git"
    work_dir.mkdir(parents=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"}
    }
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
    )
    _run_git(["init", "-q", "-b", "main"], cwd=work_dir, env=env)

    small_path = work_dir / "dir with space" / "café.py"
    small_path.parent.mkdir(parents=True)
    small_path.write_bytes(b"print('hi')\n")

    large_path = work_dir / "large.bin"
    large_path.write_bytes(b"A" * 500)

    _run_git(["add", "-A"], cwd=work_dir, env=env)

    # Create symlink (120000) and gitlink (160000) directly in the index (portable on Windows)
    git_bin = _require_git()
    sym_oid = (
        subprocess.check_output(  # noqa: S603
            [git_bin, "hash-object", "-w", "--stdin"],
            input=b"dir with space/caf\xc3\xa9.py",
            cwd=work_dir,
            env=env,
        )
        .decode("ascii")
        .strip()
    )
    _run_git(
        ["update-index", "--add", "--cacheinfo", f"120000,{sym_oid},link"],
        cwd=work_dir,
        env=env,
    )
    _run_git(["commit", "-q", "-m", "initial"], cwd=work_dir, env=env)
    c1 = _run_git(["rev-parse", "HEAD"], cwd=work_dir, env=env)
    _run_git(
        ["update-index", "--add", "--cacheinfo", f"160000,{c1},vendor/sub"],
        cwd=work_dir,
        env=env,
    )
    _run_git(["commit", "-q", "-m", "with gitlink"], cwd=work_dir, env=env)
    c2 = _run_git(["rev-parse", "HEAD"], cwd=work_dir, env=env)
    _run_git(["clone", "--bare", "-q", str(work_dir), str(bare_dir)], cwd=tmp_path, env=env)

    source = CloneSource.local_fixture(bare_dir)
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_full("main", c2, timeout=15.0)
        entries = repo.list_tree(c2)
        by_path = {e.path: e for e in entries}

        assert by_path["dir with space/café.py"].mode == "100644"
        assert by_path["link"].mode == "120000"
        assert by_path["vendor/sub"].mode == "160000"
        assert by_path["vendor/sub"].object_type == "commit"

        blob_entries = [by_path["dir with space/café.py"], by_path["large.bin"]]
        blobs = {b.path: b for b in repo.read_blobs(blob_entries, max_bytes=100)}
        assert blobs["dir with space/café.py"].data == b"print('hi')\n"
        assert blobs["large.bin"].data is None
        assert blobs["large.bin"].size == 500
        assert {p.name for p in ws.repo_dir.iterdir()} == {".git"}


def test_changed_files_add_modify_delete_and_no_renames(tmp_path: Path) -> None:
    bare, shas = make_repo(
        tmp_path,
        [
            {"keep.py": "a = 1\n", "remove.py": "old\n", "rename_src.py": "body\n" * 10},
            {"keep.py": "a = 2\n", "added.py": "new\n"},
            {"remove.py": None, "rename_src.py": None, "rename_dst.py": "body\n" * 10},
        ],
    )
    source = CloneSource.local_fixture(bare)
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_incremental("main", timeout=15.0)

        diff = repo.changed_files(shas[0], shas[2])
        assert set(diff.added_or_modified) == {"keep.py", "added.py", "rename_dst.py"}
        assert set(diff.deleted) == {"remove.py", "rename_src.py"}

        # Regression guard: invalid diff SHA raises GitCommandError rather than returning empty
        with pytest.raises(GitCommandError):
            repo.changed_files("f" * 40, shas[2])


def test_has_commit_is_ancestor_and_incremental_filter_fallback(tmp_path: Path) -> None:
    bare, shas = make_repo(
        tmp_path,
        [{"a.py": "1\n"}, {"a.py": "2\n"}],
        name="filtered.git",
        allow_filter=True,
    )
    source = CloneSource.local_fixture(bare)
    with Workspace.create(tmp_path / "ws1") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_incremental("main", timeout=15.0)
        assert repo.partial_clone is True
        assert repo.has_commit(shas[0]) is True
        assert repo.has_commit("a" * 40) is False
        assert repo.is_ancestor(shas[0], shas[1]) is True
        assert repo.is_ancestor(shas[1], shas[0]) is False

        # Divergent history (force push simulation) is detected via is_ancestor -> False
        other_bare, other_shas = make_repo(
            tmp_path, [{"other.py": "diverged\n"}], name="diverged.git"
        )
        other_src = CloneSource.local_fixture(other_bare)
        runner.run(
            [
                "fetch",
                "--no-tags",
                str(other_bare.resolve().as_uri()),
                "refs/heads/main:refs/heads/div",
            ],
            cwd=ws.repo_dir,
            source=other_src,
            timeout=10.0,
        )
        assert repo.is_ancestor(shas[1], other_shas[0]) is False
        assert repo.repository_size_bytes() > 0

    # Filter disabled server -> graceful fallback to full fetch with partial_clone=False
    nofilter_bare, nf_shas = make_repo(
        tmp_path,
        [{"x.py": "hi\n"}, {"x.py": "bye\n"}],
        name="nofilter.git",
        allow_filter=False,
    )
    nf_source = CloneSource.local_fixture(nofilter_bare)
    with Workspace.create(tmp_path / "ws2") as ws2:
        runner2 = GitRunner(hooks_dir=ws2.hooks_dir, home_dir=ws2.home_dir)
        repo2 = LocalRepository.init(runner2, nf_source, ws2.repo_dir)
        repo2.fetch_for_incremental("main", timeout=15.0)
        assert repo2.partial_clone is False
        assert repo2.has_commit(nf_shas[1]) is True


def test_commit_subject_reads_subject_and_returns_none_for_unknown_sha(tmp_path: Path) -> None:
    bare, shas = make_repo(tmp_path, [{"a.py": "1\n"}, {"a.py": "2\n"}], name="subject.git")
    source = CloneSource.local_fixture(bare)
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_incremental("main", timeout=15.0)
        assert repo.commit_subject(shas[1]) == "commit 2"
        assert repo.commit_subject("a" * 40) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("fix: escape input\n\nlong body", "fix: escape input"),
        ("  spaced\tout  subject \n", "spaced out subject"),
        ("bell\x07 and \x1b[31mred\u202e", "bell and [31mred"),
        ("\n", None),
        ("", None),
        ("x" * 300, "x" * 199 + "…"),
    ],
)
def test_sanitize_commit_subject(raw: str, expected: str | None) -> None:
    assert sanitize_commit_subject(raw) == expected
