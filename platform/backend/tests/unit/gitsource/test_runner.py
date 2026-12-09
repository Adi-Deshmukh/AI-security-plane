"""Unit tests for CloneSource, build_git_env, redact_git_output, GitRunner, and Workspace."""

from __future__ import annotations

import base64
import os
import stat
import sys
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

from aiscp.gitsource.runner import (
    GitCommandError,
    GitRunner,
    build_git_env,
    redact_git_output,
)
from aiscp.gitsource.source import CloneSource, InvalidTokenError
from aiscp.gitsource.workspace import Workspace
from aiscp.providers.base import InvalidCloneUrlError
from tests.unit.gitsource.conftest import make_repo


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://gitlab.com/acme/repo.git",
        "http://github.com/acme/repo.git",
        "ext::sh -c whoami",
        "file:///tmp/repo.git",
        "https://x-access-token:secret@github.com/acme/repo.git",
    ],
)
def test_clone_source_github_rejects_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(InvalidCloneUrlError):
        CloneSource.github(bad_url, SecretStr("ghp_validtoken123456"))


@pytest.mark.parametrize(
    "bad_token",
    [
        "",
        "ghp_with space",
        "ghp_with\nnewline",
        "ghp_with\ttab",
        "ghp_nonascii_\u00e9",
        "ghp_ctrl\x00char",
    ],
)
def test_clone_source_github_rejects_invalid_tokens_without_echo(bad_token: str) -> None:
    with pytest.raises(InvalidTokenError) as exc_info:
        CloneSource.github("https://github.com/acme/repo.git", SecretStr(bad_token))
    if bad_token.strip():
        assert bad_token not in str(exc_info.value)


def test_build_git_env_scrubs_parent_and_isolates_config(tmp_path: Path) -> None:
    hooks_dir = tmp_path / "hooks"
    home_dir = tmp_path / "home"
    parent_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows"),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "C.UTF-8",
        "AISCP_DATABASE_URL": "postgresql://supersecret",
        "GITHUB_TOKEN": "ghp_parent_secret",
        "GIT_ASKPASS": "/bin/true",
        "SSH_ASKPASS": "/bin/true",
        "GIT_DIR": str(tmp_path / "evil"),
        "GIT_WORK_TREE": str(tmp_path / "evil"),
        "GIT_EXEC_PATH": str(tmp_path / "evil"),
        "HOME": str(tmp_path / "real_home"),
    }

    source = CloneSource.github(
        "https://github.com/acme/repo.git",
        SecretStr("ghp_CANARYTOKEN123456"),
    )
    env = build_git_env(source, hooks_dir=hooks_dir, home_dir=home_dir, base_env=parent_env)

    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GCM_INTERACTIVE"] == "never"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_LFS_SKIP_SMUDGE"] == "1"
    assert env["HOME"] == str(home_dir)
    assert env["USERPROFILE"] == str(home_dir)
    assert env["XDG_CONFIG_HOME"] == str(home_dir)
    assert env["LANG"] == "en_US.UTF-8"
    assert env["LC_ALL"] == "C.UTF-8"

    for blocked in (
        "AISCP_DATABASE_URL",
        "GITHUB_TOKEN",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_EXEC_PATH",
    ):
        assert blocked not in env

    count = int(env["GIT_CONFIG_COUNT"])
    cfg = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(count)}
    assert cfg["core.hooksPath"] == str(hooks_dir)
    assert cfg["protocol.allow"] == "never"
    assert cfg["protocol.https.allow"] == "always"
    assert cfg["credential.helper"] == ""
    assert cfg["core.fsmonitor"] == "false"
    assert cfg["submodule.recurse"] == "false"
    assert cfg["fetch.recurseSubmodules"] == "false"
    assert cfg["core.longpaths"] == "true"
    assert "protocol.file.allow" not in cfg
    expected_b64 = base64.b64encode(b"x-access-token:ghp_CANARYTOKEN123456").decode("ascii")
    assert cfg["http.extraHeader"] == f"Authorization: Basic {expected_b64}"

    # Fixture source enables protocol.file.allow and omits http.extraHeader
    bare, _ = make_repo(tmp_path, [{"a.txt": "hi"}])
    fixture_env = build_git_env(
        CloneSource.local_fixture(bare),
        hooks_dir=hooks_dir,
        home_dir=home_dir,
        base_env=parent_env,
    )
    f_count = int(fixture_env["GIT_CONFIG_COUNT"])
    f_cfg = {
        fixture_env[f"GIT_CONFIG_KEY_{i}"]: fixture_env[f"GIT_CONFIG_VALUE_{i}"]
        for i in range(f_count)
    }
    assert f_cfg["protocol.file.allow"] == "always"
    assert "http.extraHeader" not in f_cfg


def test_file_protocol_blocked_by_git_when_not_fixture(tmp_path: Path) -> None:
    bare, _ = make_repo(tmp_path, [{"README.md": "hello"}])
    non_fixture_source = CloneSource(
        url=bare.resolve().as_uri(),
        auth_header=None,
        allow_file_protocol=False,
    )
    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        with pytest.raises(GitCommandError) as exc_info:
            runner.run(
                ["ls-remote", "--heads", "--", non_fixture_source.url, "refs/heads/main"],
                cwd=ws.repo_dir,
                source=non_fixture_source,
                timeout=10.0,
            )
        assert exc_info.value.code == "git_failed"


def test_redact_git_output_removes_secrets_and_caps_length() -> None:
    token = "ghp_CANARYSECRET987654"
    source = CloneSource.github("https://github.com/acme/repo.git", SecretStr(token))
    assert source.auth_header is not None
    header = source.auth_header.get_secret_value()
    b64 = header.removeprefix("Authorization: Basic ")
    noisy = f"header={header} b64={b64} raw={token} other=https://user:pass@example.com/path " + (
        "z" * 600
    )
    redacted = redact_git_output(noisy, source)
    assert len(redacted) <= 500
    assert token not in redacted
    assert b64 not in redacted
    assert header not in redacted
    assert "pass@" not in redacted


def test_runner_timeout_kills_process_tree(tmp_path: Path) -> None:
    marker = tmp_path / "still_alive.txt"
    child_script = tmp_path / "child_sleep.py"
    child_script.write_text(
        f"import pathlib, time\ntime.sleep(25)\npathlib.Path({str(marker)!r}).write_text('late')\n",
        encoding="utf-8",
    )
    parent_script = tmp_path / "parent_spawn.py"
    parent_script.write_text(
        f"import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, {str(child_script)!r}])\n"
        f"time.sleep(25)\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        wrapper = tmp_path / "slowgit.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{parent_script}" %*\r\n', encoding="utf-8")
    else:
        wrapper = tmp_path / "slowgit"
        wrapper.write_text(
            f"#!{sys.executable}\nimport runpy\nrunpy.run_path({str(parent_script)!r})\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(str(wrapper), hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        start = time.monotonic()
        with pytest.raises(GitCommandError) as exc_info:
            runner.run(["status"], cwd=ws.repo_dir, source=None, timeout=0.5)
        elapsed = time.monotonic() - start
        assert exc_info.value.code == "git_timeout"
        assert elapsed < 12.0
        assert not marker.exists()


@pytest.mark.parametrize(
    ("stderr_line", "expected_code"),
    [
        ("remote: Invalid username or token. Authentication failed for '...'", "git_auth"),
        (
            "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
            "git_auth",
        ),
        ("fatal: unable to access '...': The requested URL returned error: 403", "git_auth"),
        ("remote: Repository not found.", "git_not_found"),
        ("fatal: '/tmp/nope' does not appear to be a git repository", "git_not_found"),
        ("fatal: couldn't find remote ref refs/heads/missing", "git_not_found"),
        ("fatal: internal server error", "git_failed"),
    ],
)
def test_runner_exit_code_mapping_with_wrapper_binary(
    tmp_path: Path, stderr_line: str, expected_code: str
) -> None:
    # Wrapper script emits synthetic git stderr so every failure branch is tested deterministically.
    if sys.platform == "win32":
        wrapper = tmp_path / "fakegit.cmd"
        py_script = tmp_path / "fakegit.py"
        py_script.write_text(
            f"import sys\nsys.stderr.write({stderr_line!r} + '\\n')\nsys.exit(128)\n",
            encoding="utf-8",
        )
        wrapper.write_text(f'@"{sys.executable}" "{py_script}" %*\r\n', encoding="utf-8")
    else:
        wrapper = tmp_path / "fakegit"
        wrapper.write_text(
            f"#!{sys.executable}\nimport sys\n"
            f"sys.stderr.write({stderr_line!r} + '\\n')\nsys.exit(128)\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(str(wrapper), hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        with pytest.raises(GitCommandError) as exc_info:
            runner.run(["status"], cwd=ws.repo_dir, source=None, timeout=5.0)
        assert exc_info.value.code == expected_code


def test_workspace_cleans_readonly_files_and_rejects_onedrive(tmp_path: Path) -> None:
    onedrive_path = tmp_path / "OneDrive" / "work"
    with pytest.raises(ValueError, match="OneDrive"):
        Workspace.create(onedrive_path)

    parent = tmp_path / "workspaces"
    created_root: Path | None = None

    def _run_failing_ws() -> None:
        nonlocal created_root
        with Workspace.create(parent) as ws:
            created_root = ws.root
            ro_file = ws.repo_dir / "objects" / "pack" / "pack-test.idx"
            ro_file.parent.mkdir(parents=True, exist_ok=True)
            ro_file.write_bytes(b"pack")
            ro_file.chmod(stat.S_IREAD)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        _run_failing_ws()

    assert created_root is not None
    assert not created_root.exists()
    assert parent.exists()
