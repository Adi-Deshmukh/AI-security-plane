"""Canary PAT isolation tests proving tokens never reach argv, disk, logs, or errors."""

from __future__ import annotations

import base64
import io
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from aiscp.core.config import load_settings
from aiscp.core.logging import configure_logging
from aiscp.gitsource.acquire import LocalRepository
from aiscp.gitsource.runner import GitCommandError, GitRunner
from aiscp.gitsource.source import CloneSource
from aiscp.gitsource.workspace import Workspace
from tests.unit.gitsource.conftest import make_repo

CANARY_PAT = "ghp_CANARYPAT0000000000000000000000000000"


def test_pat_never_reaches_argv_disk_or_git_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare, shas = make_repo(tmp_path, [{"app.py": "x = 1\n"}])
    creds = f"x-access-token:{CANARY_PAT}".encode("ascii")
    canary_b64 = base64.b64encode(creds).decode("ascii")
    source = CloneSource(
        url=bare.resolve().as_uri(),
        auth_header=SecretStr(f"Authorization: Basic {canary_b64}"),
        allow_file_protocol=True,
    )

    assert CANARY_PAT not in repr(source)
    assert canary_b64 not in repr(source)

    recorded_argvs: list[list[str]] = []
    real_popen = subprocess.Popen

    def spy_popen(args: list[str], *pargs: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        recorded_argvs.append([str(a) for a in args])
        return real_popen(args, *pargs, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy_popen)

    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        repo = LocalRepository.init(runner, source, ws.repo_dir)
        repo.fetch_for_full("main", shas[0], timeout=15.0)
        entries = repo.list_tree(shas[0])
        blobs = list(repo.read_blobs(entries, max_bytes=1024))
        assert len(blobs) == 1

        assert recorded_argvs
        for argv in recorded_argvs:
            for item in argv:
                assert CANARY_PAT not in item
                assert canary_b64 not in item
                assert "Authorization" not in item

        # Verify no file inside the workspace contains the canary or its base64 encoding.
        for file_path in ws.root.rglob("*"):
            if file_path.is_file():
                raw = file_path.read_bytes()
                assert CANARY_PAT.encode("ascii") not in raw
                assert canary_b64.encode("ascii") not in raw

        cfg = runner.run(
            ["config", "--list", "--show-origin"],
            cwd=ws.repo_dir,
            source=None,
            timeout=10.0,
        )
        cfg_text = cfg.stdout.decode("utf-8", errors="replace").lower()
        assert "extraheader" not in cfg_text
        assert CANARY_PAT not in cfg_text
        assert canary_b64 not in cfg_text


def test_pat_never_leaks_on_failure_errors_or_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    valid_env: dict[str, str],
) -> None:
    creds = f"x-access-token:{CANARY_PAT}".encode("ascii")
    canary_b64 = base64.b64encode(creds).decode("ascii")
    missing_url = (tmp_path / "does_not_exist.git").resolve().as_uri()
    source = CloneSource(
        url=missing_url,
        auth_header=SecretStr(f"Authorization: Basic {canary_b64}"),
        allow_file_protocol=True,
    )

    log_buf = io.StringIO()
    configure_logging(load_settings())
    monkeypatch.setattr("sys.stderr", log_buf)

    with Workspace.create(tmp_path / "ws") as ws:
        runner = GitRunner(hooks_dir=ws.hooks_dir, home_dir=ws.home_dir)
        with pytest.raises(GitCommandError) as exc_info:
            runner.run(
                ["ls-remote", "--heads", "--", source.url, "refs/heads/main"],
                cwd=ws.repo_dir,
                source=source,
                timeout=10.0,
            )

    err = exc_info.value
    assert CANARY_PAT not in err.safe_message
    assert canary_b64 not in err.safe_message
    assert CANARY_PAT not in err.detail
    assert canary_b64 not in err.detail
    assert CANARY_PAT not in str(err)
    assert canary_b64 not in str(err)

    logged = log_buf.getvalue()
    assert CANARY_PAT not in logged
    assert canary_b64 not in logged
