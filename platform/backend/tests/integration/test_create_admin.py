"""Admin bootstrap service and the ``aiscp create-admin`` CLI on real PostgreSQL."""

import getpass
import io
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiscp import cli
from aiscp.core.config import ConfigError
from aiscp.devtools.with_db_lock import TEST_DB_LOCK_KEY
from aiscp.identity.models import Membership, MembershipRole, User
from aiscp.identity.passwords import verify_password
from aiscp.identity.service import (
    ADMIN_BOOTSTRAP_LOCK_KEY,
    AdminBootstrapService,
    AdminExistsError,
    InvalidEmailError,
    WeakPasswordError,
)

PASSWORD = "a-long-and-unusual-passphrase"


def _user_count(db: Session) -> int:
    return db.execute(select(func.count()).select_from(User)).scalar_one()


# --- AdminBootstrapService ------------------------------------------------------------------


def test_create_admin_creates_user_and_owner_membership(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    user = AdminBootstrapService(db_session).create_admin("  Admin@Example.COM ", PASSWORD)

    assert user.email == "admin@example.com"
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert verify_password(user.password_hash, PASSWORD)
    membership = db_session.scalars(select(Membership).where(Membership.user_id == user.id)).one()
    assert membership.organization_id == default_org_id
    assert membership.role == MembershipRole.OWNER.value


def test_create_admin_refuses_when_a_user_exists(db_session: Session) -> None:
    AdminBootstrapService(db_session).create_admin("admin@example.com", PASSWORD)

    with pytest.raises(AdminExistsError):
        AdminBootstrapService(db_session).create_admin("second@example.com", PASSWORD)
    assert _user_count(db_session) == 1


@pytest.mark.parametrize("password", ["short", "password1234", "admin"])
def test_create_admin_rejects_weak_passwords(db_session: Session, password: str) -> None:
    with pytest.raises(WeakPasswordError) as excinfo:
        AdminBootstrapService(db_session).create_admin("admin@example.com", password)
    assert password not in str(excinfo.value)
    assert _user_count(db_session) == 0


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "", "x@y.test"])
def test_create_admin_rejects_invalid_email(db_session: Session, email: str) -> None:
    with pytest.raises(InvalidEmailError):
        AdminBootstrapService(db_session).create_admin(email, PASSWORD)
    assert _user_count(db_session) == 0


def test_error_types_are_value_errors() -> None:
    assert issubclass(AdminExistsError, ValueError)
    assert issubclass(WeakPasswordError, ValueError)
    assert issubclass(InvalidEmailError, ValueError)


# --- CLI ------------------------------------------------------------------------------------


@pytest.fixture
def cli_db(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """Route the CLI's ``session_scope`` into the rolled-back test session."""

    @contextmanager
    def fake_scope(_settings: Any = None) -> Iterator[Session]:
        yield db_session
        db_session.commit()

    monkeypatch.setattr(cli, "load_settings", lambda: object())
    monkeypatch.setattr(cli, "session_scope", fake_scope)
    return db_session


def _prompt(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[str]:
    prompts: list[str] = []
    queue = list(answers)

    def fake_getpass(prompt: str = "Password: ", stream: Any = None) -> str:
        prompts.append(prompt)
        return queue.pop(0)

    monkeypatch.setattr(getpass, "getpass", fake_getpass)
    return prompts


def test_cli_creates_admin_and_prints_email_only(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts = _prompt(monkeypatch, PASSWORD, PASSWORD)

    code = cli.main(["create-admin", "--email", "a@b.example"])

    out, err = capsys.readouterr()
    assert code == 0
    assert out.strip() == "Admin created: a@b.example"
    assert PASSWORD not in out + err
    assert len(prompts) == 2
    assert _user_count(cli_db) == 1


def test_cli_rejects_mismatched_confirmation(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prompt(monkeypatch, PASSWORD, PASSWORD + "x")

    code = cli.main(["create-admin", "--email", "a@b.example"])

    out, err = capsys.readouterr()
    assert code == 2
    assert "Passwords do not match" in err
    assert PASSWORD not in out + err
    assert _user_count(cli_db) == 0


def test_cli_rejects_weak_password(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prompt(monkeypatch, "password1234", "password1234")

    code = cli.main(["create-admin", "--email", "a@b.example"])

    out, err = capsys.readouterr()
    assert code == 2
    assert "password1234" not in out + err
    assert err.strip() != ""
    assert _user_count(cli_db) == 0


def test_cli_refuses_when_admin_exists(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    AdminBootstrapService(cli_db).create_admin("first@example.com", PASSWORD)
    _prompt(monkeypatch, PASSWORD, PASSWORD)

    code = cli.main(["create-admin", "--email", "a@b.example"])

    _out, err = capsys.readouterr()
    assert code == 2
    assert "already exists" in err
    assert _user_count(cli_db) == 1


def test_cli_reports_config_error_with_exit_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> Any:
        raise ConfigError("invalid configuration:\n  AISCP_DATABASE_URL: missing")

    monkeypatch.setattr(cli, "load_settings", broken)
    _prompt(monkeypatch, PASSWORD, PASSWORD)

    code = cli.main(["create-admin", "--email", "a@b.example"])

    _out, err = capsys.readouterr()
    assert code == 2
    assert "AISCP_DATABASE_URL" in err


def test_cli_has_no_password_option(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["create-admin", "--email", "a@b.example", "--password", PASSWORD])
    assert excinfo.value.code == 2
    capsys.readouterr()

    with pytest.raises(SystemExit) as help_exit:
        cli.main(["create-admin", "--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert "--email" in help_text
    assert "--password-stdin" in help_text
    assert re.search(r"--password(?!-stdin)", help_text) is None


def test_cli_rejects_abbreviated_password_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """argparse prefix matching must not turn ``--password X`` into ``--password-stdin``."""
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["create-admin", "--email", "a@b.example", "--password"])
    assert excinfo.value.code == 2
    capsys.readouterr()


def test_cli_requires_email(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["create-admin"])
    assert excinfo.value.code == 2


def test_admin_bootstrap_lock_key_differs_from_test_db_lock_key() -> None:
    # A shared key would make create_admin block forever on the lock held by the test session.
    assert ADMIN_BOOTSTRAP_LOCK_KEY != TEST_DB_LOCK_KEY


# --- CLI --password-stdin -------------------------------------------------------------------


def _stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    def no_getpass(prompt: str = "Password: ", stream: Any = None) -> str:
        raise AssertionError("getpass must not be used with --password-stdin")

    monkeypatch.setattr(getpass, "getpass", no_getpass)
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


@pytest.mark.parametrize("ending", ["\n", "\r\n", ""])
def test_cli_password_stdin_creates_admin(
    cli_db: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    ending: str,
) -> None:
    _stdin(monkeypatch, PASSWORD + ending)

    code = cli.main(["create-admin", "--email", "a@b.example", "--password-stdin"])

    out, err = capsys.readouterr()
    assert code == 0
    assert out.strip() == "Admin created: a@b.example"
    assert PASSWORD not in out + err
    user = cli_db.scalars(select(User)).one()
    assert verify_password(user.password_hash, PASSWORD)


def test_cli_password_stdin_reads_only_the_first_line(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stdin(monkeypatch, PASSWORD + "\nsecond-line-ignored\n")

    code = cli.main(["create-admin", "--email", "a@b.example", "--password-stdin"])

    capsys.readouterr()
    assert code == 0
    user = cli_db.scalars(select(User)).one()
    assert verify_password(user.password_hash, PASSWORD)


def test_cli_password_stdin_keeps_inner_whitespace(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    padded = "  " + PASSWORD + "  "
    _stdin(monkeypatch, padded + "\n")

    code = cli.main(["create-admin", "--email", "a@b.example", "--password-stdin"])

    capsys.readouterr()
    assert code == 0
    user = cli_db.scalars(select(User)).one()
    assert verify_password(user.password_hash, padded)


@pytest.mark.parametrize("text", ["", "\n", "\r\n"])
def test_cli_password_stdin_rejects_empty_input(
    cli_db: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
) -> None:
    _stdin(monkeypatch, text)

    code = cli.main(["create-admin", "--email", "a@b.example", "--password-stdin"])

    _out, err = capsys.readouterr()
    assert code == 2
    assert "No password received on stdin" in err
    assert _user_count(cli_db) == 0


def test_cli_password_stdin_applies_policy_without_echo(
    cli_db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stdin(monkeypatch, "password1234\n")

    code = cli.main(["create-admin", "--email", "a@b.example", "--password-stdin"])

    out, err = capsys.readouterr()
    assert code == 2
    assert err.strip() != ""
    assert "password1234" not in out + err
    assert _user_count(cli_db) == 0


def _run_cli_subprocess(args: list[str], stdin_text: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("AISCP_")}
    return subprocess.run(  # noqa: S603 - fixed interpreter and module, test-controlled args
        [sys.executable, "-m", "aiscp.cli", *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


def test_cli_password_stdin_subprocess_empty_pipe() -> None:
    result = _run_cli_subprocess(["create-admin", "--email", "a@b.example", "--password-stdin"], "")

    assert result.returncode == 2
    assert "No password received on stdin" in result.stderr


def test_cli_password_stdin_subprocess_weak_password_not_echoed() -> None:
    result = _run_cli_subprocess(
        ["create-admin", "--email", "a@b.example", "--password-stdin"], "password1234\n"
    )

    assert result.returncode == 2
    assert "password1234" not in result.stdout + result.stderr
    assert result.stderr.strip() != ""
