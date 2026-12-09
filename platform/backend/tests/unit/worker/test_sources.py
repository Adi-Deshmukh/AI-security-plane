"""Unit tests for clone source resolution and guarded test-only fixture override."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from pydantic import SecretStr

from aiscp.core.config import Settings, load_settings
from aiscp.core.logging import configure_logging
from aiscp.providers.base import InvalidCloneUrlError
from aiscp.scans.models import ScanFailureCode
from aiscp.worker.sources import PipelineFailure, RepositoryRef, clone_source_for


def _repo_ref(
    *,
    owner: str = "acme",
    name: str = "app",
    clone_url: str = "https://github.com/acme/app.git",
) -> RepositoryRef:
    return RepositoryRef(
        organization_id=uuid.UUID("01970000-0000-7000-8000-000000000001"),
        repository_id=uuid.UUID("01970000-0000-7000-8000-000000000100"),
        owner=owner,
        name=name,
        clone_url=clone_url,
        default_branch="main",
        can_read=True,
        last_scanned_sha=None,
    )


def _settings_with_override(valid_env: dict[str, str], override_dir: Path | None) -> Settings:
    os.environ["AISCP_DATABASE_URL"] = valid_env["AISCP_TEST_DATABASE_URL"]
    if override_dir is not None:
        os.environ["AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR"] = str(override_dir)
    else:
        os.environ.pop("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR", None)
    return load_settings()


def test_github_source_without_override(valid_env: dict[str, str]) -> None:
    settings = _settings_with_override(valid_env, None)
    called = 0

    def load_token() -> SecretStr:
        nonlocal called
        called += 1
        return SecretStr("ghp_CANARYTESTTOKEN00000000000000000000")

    source = clone_source_for(settings, _repo_ref(), load_token)
    assert called == 1
    assert source.url == "https://github.com/acme/app.git"
    assert source.allow_file_protocol is False
    assert source.auth_header is not None

    with pytest.raises(InvalidCloneUrlError):
        clone_source_for(
            settings,
            _repo_ref(clone_url="https://gitlab.com/acme/app.git"),
            load_token,
        )


def test_override_uses_local_fixture_never_calls_load_token_and_warns(
    tmp_path: Path,
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_dir = tmp_path / "override_repos"
    fixture_repo = override_dir / "acme__app.git"
    fixture_repo.mkdir(parents=True)
    settings = _settings_with_override(valid_env, override_dir)

    log_buf = io.StringIO()
    configure_logging(settings)
    monkeypatch.setattr("sys.stderr", log_buf)

    def forbidden_loader() -> SecretStr:
        raise AssertionError("load_token must not be called when override is active")

    source = clone_source_for(settings, _repo_ref(), forbidden_loader)
    assert source.allow_file_protocol is True
    assert source.auth_header is None
    assert source.url == fixture_repo.resolve().as_uri()

    logged = log_buf.getvalue()
    assert "scan.clone_source.override_active" in logged
    assert str(override_dir) not in logged


def test_override_rejects_missing_repo_invalid_names_and_escape(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    override_dir = tmp_path / "override_repos"
    override_dir.mkdir(parents=True)
    settings = _settings_with_override(valid_env, override_dir)

    def unused() -> SecretStr:
        return SecretStr("ghp_unused")

    with pytest.raises(PipelineFailure) as exc_info:
        clone_source_for(settings, _repo_ref(owner="acme", name="missing"), unused)
    assert exc_info.value.code == ScanFailureCode.GIT_NOT_FOUND

    for bad_owner, bad_name in [("..", "app"), ("acme", "sub/app"), ("ac/me", "app")]:
        with pytest.raises((ValueError, InvalidCloneUrlError)):
            clone_source_for(settings, _repo_ref(owner=bad_owner, name=bad_name), unused)

    outside_target = tmp_path / "outside_repo"
    outside_target.mkdir(parents=True)
    escaped_entry = override_dir / "acme__escaped.git"
    if sys.platform == "win32":
        cmd = shutil.which("cmd")
        assert cmd is not None
        # NTFS directory junction requires no special privilege on Windows.
        subprocess.run(  # noqa: S603
            [cmd, "/c", "mklink", "/J", str(escaped_entry), str(outside_target)],
            check=True,
            capture_output=True,
        )
    else:
        escaped_entry.symlink_to(outside_target, target_is_directory=True)

    with pytest.raises(ValueError, match="escaped"):
        clone_source_for(settings, _repo_ref(owner="acme", name="escaped"), unused)
