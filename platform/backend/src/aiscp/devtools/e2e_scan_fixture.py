"""Create and advance the local fixture repository used by automated E2E runs.

Strictly guarded to databases whose name ends in ``_e2e``. Never imported by application code.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

import aiscp.identity.models  # noqa: F401 - register users/organizations FKs in SQLAlchemy metadata
import aiscp.scans.models  # noqa: F401 - register scans FKs in SQLAlchemy metadata
from aiscp.core.config import ConfigError, Settings, load_settings
from aiscp.core.db import SessionFactory, create_db_engine
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID
from aiscp.repositories.models import Repository
from aiscp.settings.models import AIProviderConfig, Credential, CredentialKind

FIXTURE_OWNER: Final[str] = "e2e-owner"
FIXTURE_NAME: Final[str] = "vulnerable-app"
FIXTURE_FULL_NAME: Final[str] = f"{FIXTURE_OWNER}/{FIXTURE_NAME}"
FIXTURE_BARE_NAME: Final[str] = f"{FIXTURE_OWNER}__{FIXTURE_NAME}.git"
FIXTURE_CLONE_URL: Final[str] = f"https://github.com/{FIXTURE_FULL_NAME}.git"
FIXTURE_HTML_URL: Final[str] = f"https://github.com/{FIXTURE_FULL_NAME}"
FIXTURE_PROVIDER_REPO_ID: Final[int] = 990001
FIXTURE_BRANCH: Final[str] = "main"
FIXTURE_CANARY_KEY: Final[str] = "AKIAE2ECANARY0000001"

_AUTHOR_NAME: Final[str] = "AISCP E2E Fixture"
_AUTHOR_EMAIL: Final[str] = "e2e-fixture@aiscp.invalid"
_INITIAL_COMMIT_TS: Final[datetime] = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
_ADVANCE_COMMIT_TS: Final[datetime] = datetime(2026, 12, 8, 12, 5, tzinfo=UTC)

_COMMIT_1_FILES: Final[dict[str, str]] = {
    "app/db.py": (
        "def fetch_user(cursor: object, user_id: str) -> None:\n"
        '    cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")\n'
    ),
    "app/settings.py": f'CLOUD_KEY = "{FIXTURE_CANARY_KEY}"\n',
    "docs/readme.md": "# Sample App\n\nFixture documentation.\n",
}

_SHELL_FILE_CONTENT: Final[str] = (
    "import subprocess\n\ndef run_diag(cmd: str) -> None:\n    subprocess.run(cmd, shell=True)\n"
)

_LEGACY_FILE_CONTENT: Final[str] = (
    "def legacy_query(cursor: object, user_id: str) -> None:\n"
    '    cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")\n'
)
_ADVANCE_REMEDIATION_COMMIT_TS: Final[datetime] = datetime(2026, 12, 8, 12, 10, tzinfo=UTC)


class FixtureDatabaseError(Exception):
    """Raised when the configured database is missing or does not end in ``_e2e``."""


def _scrubbed_git_env(commit_iso: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TMP", "TEMP", "TMPDIR"):
        val = os.environ.get(key)
        if val:
            env[key] = val
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": _AUTHOR_NAME,
            "GIT_AUTHOR_EMAIL": _AUTHOR_EMAIL,
            "GIT_COMMITTER_NAME": _AUTHOR_NAME,
            "GIT_COMMITTER_EMAIL": _AUTHOR_EMAIL,
            "GIT_AUTHOR_DATE": commit_iso,
            "GIT_COMMITTER_DATE": commit_iso,
        }
    )
    return env


def _git(
    args: Sequence[str],
    *,
    cwd: Path | None = None,
    commit_iso: str = "2026-12-08T12:00:00+00:00",
) -> str:
    git_exe = shutil.which("git")
    if git_exe is None:
        raise FileNotFoundError("git executable not found on PATH")
    proc = subprocess.run(  # noqa: S603
        [git_exe, *args],
        cwd=str(cwd) if cwd is not None else None,
        env=_scrubbed_git_env(commit_iso),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def resolve_fixture_database_url(
    settings: Settings | None = None,
    *,
    allow_test_db: bool = False,
) -> str:
    """Validate and return the fixture target DB URL; refuse anything not ending in ``_e2e``."""
    cfg = load_settings() if settings is None else settings
    raw_url = cfg.database_url.get_secret_value()
    try:
        parsed = make_url(raw_url)
    except ArgumentError:
        raise FixtureDatabaseError("AISCP_DATABASE_URL is not a valid database URL") from None
    db_name = parsed.database or ""
    allowed = db_name.endswith("_e2e") or (allow_test_db and db_name.endswith("_test"))
    if not allowed:
        raise FixtureDatabaseError(
            "e2e_scan_fixture only operates on a database ending in '_e2e'; refusing to run"
        )
    return raw_url


def _ensure_bare_repo(bare_dir: Path) -> None:
    if not (bare_dir / "HEAD").exists():
        bare_dir.mkdir(parents=True, exist_ok=True)
        _git(["init", "--bare", "--initial-branch", FIXTURE_BRANCH], cwd=bare_dir)
    _git(["config", "uploadpack.allowFilter", "true"], cwd=bare_dir)
    _git(["config", "uploadpack.allowAnySHA1InWant", "true"], cwd=bare_dir)


def _ensure_initial_commit(bare_dir: Path, work_dir: Path) -> str:
    bare_url = bare_dir.resolve().as_uri()
    iso = _INITIAL_COMMIT_TS.isoformat()
    if not (work_dir / ".git").exists():
        work_dir.mkdir(parents=True, exist_ok=True)
        _git(["init", "--initial-branch", FIXTURE_BRANCH], cwd=work_dir, commit_iso=iso)
        _git(["remote", "add", "origin", bare_url], cwd=work_dir, commit_iso=iso)
        for rel_path, content in _COMMIT_1_FILES.items():
            target = work_dir / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        _git(["add", "-A"], cwd=work_dir, commit_iso=iso)
        _git(["commit", "-m", "chore: initial fixture commit"], cwd=work_dir, commit_iso=iso)
        _git(["push", "-u", "origin", FIXTURE_BRANCH], cwd=work_dir, commit_iso=iso)
    return _git(["rev-parse", "HEAD"], cwd=work_dir, commit_iso=iso)


def _upsert_repository(db_url: str, head_sha: str) -> str:
    engine = create_db_engine(db_url)
    try:
        factory = SessionFactory(engine)
        with factory() as session:
            existing = session.scalar(
                select(Repository).where(
                    Repository.organization_id == DEFAULT_ORGANIZATION_ID,
                    Repository.provider == "github",
                    Repository.full_name == FIXTURE_FULL_NAME,
                )
            )
            if existing is None:
                repo = Repository(
                    id=uuid.uuid7(),
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    provider="github",
                    provider_repo_id=FIXTURE_PROVIDER_REPO_ID,
                    owner=FIXTURE_OWNER,
                    name=FIXTURE_NAME,
                    full_name=FIXTURE_FULL_NAME,
                    clone_url=FIXTURE_CLONE_URL,
                    html_url=FIXTURE_HTML_URL,
                    default_branch=FIXTURE_BRANCH,
                    is_private=False,
                    connection_status="connected",
                    can_read=True,
                    can_write=False,
                    last_commit_sha=head_sha,
                    last_commit_message="chore: initial fixture commit",
                    last_commit_author=_AUTHOR_NAME,
                    last_commit_at=_INITIAL_COMMIT_TS,
                    last_synced_at=_INITIAL_COMMIT_TS,
                )
                session.add(repo)
                session.commit()
                return str(repo.id)
            existing.clone_url = FIXTURE_CLONE_URL
            existing.default_branch = FIXTURE_BRANCH
            existing.connection_status = "connected"
            existing.can_read = True
            existing.last_commit_sha = head_sha
            session.commit()
            return str(existing.id)
    finally:
        engine.dispose()


def _disable_ai_provider(db_url: str) -> None:
    """Remove any AI provider config and AI key from the e2e/test database.

    Quick task 261209-0o7: scans now call the configured AI provider. Other e2e specs store a
    canary AI key, so without this the e2e scan would send fixture code to a real provider. The
    e2e scan therefore always runs regex-only ("AI analysis did not run").
    """
    engine = create_db_engine(db_url)
    try:
        with SessionFactory(engine)() as session:
            session.execute(
                delete(AIProviderConfig).where(
                    AIProviderConfig.organization_id == DEFAULT_ORGANIZATION_ID
                )
            )
            session.execute(
                delete(Credential).where(
                    Credential.organization_id == DEFAULT_ORGANIZATION_ID,
                    Credential.kind == CredentialKind.AI_API_KEY.value,
                )
            )
            session.commit()
    finally:
        engine.dispose()


def init_fixture(
    fixtures_dir: Path,
    work_dir: Path,
    *,
    settings: Settings | None = None,
    allow_test_db: bool = False,
) -> dict[str, str]:
    """Create bare + working fixture repos and seed the ``repositories`` row idempotently."""
    db_url = resolve_fixture_database_url(settings, allow_test_db=allow_test_db)
    bare_dir = fixtures_dir / FIXTURE_BARE_NAME
    _ensure_bare_repo(bare_dir)
    head_sha = _ensure_initial_commit(bare_dir, work_dir)
    repository_id = _upsert_repository(db_url, head_sha)
    _disable_ai_provider(db_url)
    return {"repository_id": repository_id, "head_sha": head_sha}


def advance_fixture(work_dir: Path) -> dict[str, str]:
    """Create the incremental-scan commit (remove settings canary, add shell command file)."""
    iso = _ADVANCE_COMMIT_TS.isoformat()
    settings_file = work_dir / "app" / "settings.py"
    if settings_file.exists():
        settings_file.unlink()
    shell_file = work_dir / "app" / "shell.py"
    shell_file.parent.mkdir(parents=True, exist_ok=True)
    shell_file.write_text(_SHELL_FILE_CONTENT, encoding="utf-8", newline="\n")
    _git(["add", "-A"], cwd=work_dir, commit_iso=iso)
    _git(["commit", "-m", "feat: replace config with diag helper"], cwd=work_dir, commit_iso=iso)
    _git(["push", "origin", FIXTURE_BRANCH], cwd=work_dir, commit_iso=iso)
    new_sha = _git(["rev-parse", "HEAD"], cwd=work_dir, commit_iso=iso)
    return {"head_sha": new_sha}


def advance_remediation_fixture(work_dir: Path) -> dict[str, str]:
    """Add the legacy SQL-injection file used by the auto-remediation E2E (quick 261209-aut)."""
    iso = _ADVANCE_REMEDIATION_COMMIT_TS.isoformat()
    legacy_file = work_dir / "app" / "legacy.py"
    legacy_file.parent.mkdir(parents=True, exist_ok=True)
    legacy_file.write_text(_LEGACY_FILE_CONTENT, encoding="utf-8", newline="\n")
    _git(["add", "-A"], cwd=work_dir, commit_iso=iso)
    _git(
        ["commit", "-m", "feat: add legacy query helper (e2e remediation fixture)"],
        cwd=work_dir,
        commit_iso=iso,
    )
    _git(["push", "origin", FIXTURE_BRANCH], cwd=work_dir, commit_iso=iso)
    new_sha = _git(["rev-parse", "HEAD"], cwd=work_dir, commit_iso=iso)
    return {"head_sha": new_sha}


def reset_e2e_audit(
    *,
    settings: Settings | None = None,
    allow_test_db: bool = False,
) -> None:
    """Clear append-only audit rows in the ``_e2e`` DB before ``alembic downgrade base``."""
    db_url = resolve_fixture_database_url(settings, allow_test_db=allow_test_db)
    engine = create_db_engine(db_url)
    try:
        with engine.begin() as conn:
            exists = conn.execute(text("SELECT to_regclass('public.audit_events')")).scalar()
            if exists is not None:
                conn.execute(text("ALTER TABLE audit_events DISABLE TRIGGER ALL"))
                try:
                    conn.execute(text("DELETE FROM audit_events"))
                finally:
                    conn.execute(text("ALTER TABLE audit_events ENABLE TRIGGER ALL"))
    finally:
        engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aiscp.devtools.e2e_scan_fixture")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Create bare/work fixture repos and seed DB row")
    p_init.add_argument("--fixtures-dir", required=True)
    p_init.add_argument("--work-dir", required=True)

    p_adv = sub.add_parser("advance", help="Add incremental commit and push to bare repo")
    p_adv.add_argument("--work-dir", required=True)

    p_adv_rem = sub.add_parser(
        "advance-remediation",
        help="Add the legacy SQL-injection file for the remediation E2E",
    )
    p_adv_rem.add_argument("--work-dir", required=True)

    sub.add_parser(
        "reset-audit",
        help="Clear audit_events on an _e2e database before alembic downgrade base",
    )

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "init":
        try:
            payload = init_fixture(Path(args.fixtures_dir), Path(args.work_dir))
        except (ConfigError, FixtureDatabaseError) as err:
            print(str(err), file=sys.stderr)
            return 2
        print(json.dumps(payload))
        return 0

    if args.command == "reset-audit":
        try:
            reset_e2e_audit()
        except (ConfigError, FixtureDatabaseError) as err:
            print(str(err), file=sys.stderr)
            return 2
        return 0

    if args.command == "advance-remediation":
        payload = advance_remediation_fixture(Path(args.work_dir))
        print(json.dumps(payload))
        return 0

    payload = advance_fixture(Path(args.work_dir))
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
