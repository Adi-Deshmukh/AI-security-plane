"""Shared fixtures and bare-repository helpers for gitsource unit tests."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path


def _require_git() -> str:
    git_bin = shutil.which("git")
    if git_bin is None:
        raise RuntimeError("git binary is required on PATH for gitsource tests.")
    return git_bin


def _run_git(args: Sequence[str], *, cwd: Path, env: dict[str, str]) -> str:
    git_bin = _require_git()
    # Test fixture helper calling resolved git binary with fixed env and shell=False.
    res = subprocess.run(  # noqa: S603
        [git_bin, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return res.stdout.strip()


def make_repo(
    tmp_path: Path,
    commits: Sequence[dict[str, str | bytes | None]],
    *,
    name: str = "origin.git",
    branch: str = "main",
    allow_filter: bool = True,
    allow_any_sha1: bool = True,
) -> tuple[Path, list[str]]:
    """Create a bare git repository populated with the specified linear commits."""
    work_dir = tmp_path / f"{name}_work"
    bare_dir = tmp_path / name
    work_dir.mkdir(parents=True, exist_ok=True)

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
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_AUTHOR_EMAIL": "author@example.invalid",
            "GIT_COMMITTER_NAME": "Test Committer",
            "GIT_COMMITTER_EMAIL": "committer@example.invalid",
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        }
    )

    _run_git(["init", "-q", "-b", branch], cwd=work_dir, env=env)
    shas: list[str] = []
    for idx, changes in enumerate(commits, start=1):
        for rel_path, content in changes.items():
            target = work_dir / rel_path
            if content is None:
                if target.exists():
                    target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                data = content.encode("utf-8") if isinstance(content, str) else content
                target.write_bytes(data)
        _run_git(["add", "-A"], cwd=work_dir, env=env)
        _run_git(["commit", "-q", "--allow-empty", "-m", f"commit {idx}"], cwd=work_dir, env=env)
        shas.append(_run_git(["rev-parse", "HEAD"], cwd=work_dir, env=env))

    _run_git(["clone", "--bare", "-q", str(work_dir), str(bare_dir)], cwd=tmp_path, env=env)
    # GitHub supports filter and arbitrary SHA-1 wants when enabled; mirror that for tests.
    _run_git(
        ["config", "uploadpack.allowFilter", "true" if allow_filter else "false"],
        cwd=bare_dir,
        env=env,
    )
    _run_git(
        ["config", "uploadpack.allowAnySHA1InWant", "true" if allow_any_sha1 else "false"],
        cwd=bare_dir,
        env=env,
    )
    return bare_dir, shas
