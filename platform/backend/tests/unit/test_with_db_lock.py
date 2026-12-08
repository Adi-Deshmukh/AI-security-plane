"""Unit tests for the test-database URL guard (no Postgres needed)."""

from pathlib import Path

import pytest

from aiscp.devtools.with_db_lock import (
    TestDatabaseUrlError,
    main,
    resolve_test_database_url,
)

SECRET_PW = "pw-should-never-appear"


def test_missing_url_names_the_variable(clean_env: pytest.MonkeyPatch) -> None:
    with pytest.raises(TestDatabaseUrlError, match="AISCP_TEST_DATABASE_URL"):
        resolve_test_database_url()


def test_refuses_a_database_not_ending_in_test(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv(
        "AISCP_TEST_DATABASE_URL", f"postgresql+psycopg://u:{SECRET_PW}@127.0.0.1:5432/aiscp"
    )
    with pytest.raises(TestDatabaseUrlError, match="_test") as excinfo:
        resolve_test_database_url()
    assert SECRET_PW not in str(excinfo.value)


def test_reads_the_url_from_the_env_file(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    url = f"postgresql+psycopg://u:{SECRET_PW}@127.0.0.1:5432/aiscp_test"
    env_file = tmp_path / "backend.env"
    env_file.write_text(f"AISCP_TEST_DATABASE_URL={url}\n", encoding="utf-8")
    clean_env.setenv("AISCP_ENV_FILE", str(env_file))
    assert resolve_test_database_url() == url


def test_environment_wins_over_env_file(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env_file = tmp_path / "backend.env"
    env_file.write_text(
        "AISCP_TEST_DATABASE_URL=postgresql+psycopg://u:p@h:5432/aiscp\n", encoding="utf-8"
    )
    clean_env.setenv("AISCP_ENV_FILE", str(env_file))
    clean_env.setenv("AISCP_TEST_DATABASE_URL", "postgresql+psycopg://u:p@h:5432/other_test")
    assert resolve_test_database_url().endswith("/other_test")


@pytest.mark.parametrize("argv", [[], ["--"], ["echo", "hi"]])
def test_main_without_separator_and_command_exits_2(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(argv) == 2
    assert "usage" in capsys.readouterr().err


def test_main_refuses_unsafe_url_without_printing_it(
    clean_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_env.setenv(
        "AISCP_TEST_DATABASE_URL", f"postgresql+psycopg://u:{SECRET_PW}@127.0.0.1:5432/aiscp"
    )
    assert main(["--", "python", "-c", "pass"]) == 2
    captured = capsys.readouterr()
    assert SECRET_PW not in captured.err + captured.out
