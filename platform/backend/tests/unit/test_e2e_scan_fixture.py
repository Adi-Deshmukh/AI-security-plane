"""Tests for the E2E scan fixture devtool."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from aiscp.core.config import load_settings
from aiscp.core.db import SessionFactory, create_db_engine
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID
from aiscp.devtools.e2e_scan_fixture import (
    FIXTURE_BARE_NAME,
    FIXTURE_CANARY_KEY,
    FIXTURE_FULL_NAME,
    init_fixture,
    main,
)
from aiscp.repositories.models import Repository


def _git_out(repo: Path, *args: str) -> str:
    git_exe = shutil.which("git")
    assert git_exe is not None
    return subprocess.run(  # noqa: S603
        [git_exe, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_init_cli_refuses_non_e2e_database_without_writing_files(
    tmp_path: Path,
    valid_env: dict[str, str],
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixtures_dir = tmp_path / "fixtures"
    work_dir = tmp_path / "work"
    monkeypatch.setenv("AISCP_DATABASE_URL", test_database_url)

    rc = main(["init", "--fixtures-dir", str(fixtures_dir), "--work-dir", str(work_dir)])
    assert rc == 2
    assert not fixtures_dir.exists()
    assert not work_dir.exists()
    assert main(["reset-audit"]) == 2


def test_init_idempotent_and_advance_pushes_incremental_commit(
    tmp_path: Path,
    valid_env: dict[str, str],
    migrated_database: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixtures_dir = tmp_path / "fixtures"
    work_dir = tmp_path / "work"
    settings = load_settings(database_url=migrated_database)

    first = init_fixture(fixtures_dir, work_dir, settings=settings, allow_test_db=True)
    second = init_fixture(fixtures_dir, work_dir, settings=settings, allow_test_db=True)
    assert first["repository_id"] == second["repository_id"]
    assert first["head_sha"] == second["head_sha"]

    bare_dir = fixtures_dir / FIXTURE_BARE_NAME
    assert bare_dir.is_dir()
    allow_filter = _git_out(bare_dir, "config", "--get", "uploadpack.allowFilter")
    allow_any = _git_out(bare_dir, "config", "--get", "uploadpack.allowAnySHA1InWant")
    assert allow_filter == "true"
    assert allow_any == "true"
    assert FIXTURE_CANARY_KEY in (work_dir / "app" / "settings.py").read_text(encoding="utf-8")

    engine = create_db_engine(migrated_database)
    try:
        with SessionFactory(engine)() as session:
            rows = list(
                session.scalars(
                    select(Repository).where(
                        Repository.organization_id == DEFAULT_ORGANIZATION_ID,
                        Repository.full_name == FIXTURE_FULL_NAME,
                    )
                )
            )
            assert len(rows) == 1
            assert str(rows[0].id) == first["repository_id"]
            assert rows[0].can_read is True
    finally:
        with SessionFactory(engine)() as session:
            session.execute(delete(Repository).where(Repository.full_name == FIXTURE_FULL_NAME))
            session.commit()
        engine.dispose()

    rc = main(["advance", "--work-dir", str(work_dir)])
    assert rc == 0
    adv_out = json.loads(capsys.readouterr().out)
    assert adv_out["head_sha"] != first["head_sha"]
    assert not (work_dir / "app" / "settings.py").exists()
    assert (work_dir / "app" / "shell.py").exists()

    bare_head = _git_out(bare_dir, "rev-parse", "refs/heads/main")
    assert bare_head == adv_out["head_sha"]

    commit_count = _git_out(bare_dir, "rev-list", "--count", "refs/heads/main")
    assert commit_count == "2"

    # Quick 261209-aut: a second advance adds the SQL-injection file the remediation E2E uses.
    rc = main(["advance-remediation", "--work-dir", str(work_dir)])
    assert rc == 0
    adv2_out = json.loads(capsys.readouterr().out)
    assert adv2_out["head_sha"] != adv_out["head_sha"]
    legacy = work_dir / "app" / "legacy.py"
    assert legacy.exists()
    assert "cursor.execute" in legacy.read_text(encoding="utf-8")
    assert _git_out(bare_dir, "rev-parse", "refs/heads/main") == adv2_out["head_sha"]
    assert _git_out(bare_dir, "rev-list", "--count", "refs/heads/main") == "3"
