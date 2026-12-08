"""Unit tests for the e2e-database URL guard and runner (no Postgres needed)."""

import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from aiscp.devtools.with_e2e_db import E2EDatabaseUrlError, main, resolve_e2e_database_url

SECRET_PW = "pw-should-never-appear"


def _url(database: str) -> str:
    return f"postgresql+psycopg://u:{SECRET_PW}@127.0.0.1:5432/{database}"


def test_missing_urls_name_both_variables(clean_env: pytest.MonkeyPatch) -> None:
    with pytest.raises(E2EDatabaseUrlError) as excinfo:
        resolve_e2e_database_url()
    assert "AISCP_E2E_DATABASE_URL" in str(excinfo.value)
    assert "AISCP_TEST_DATABASE_URL" in str(excinfo.value)


def test_derives_e2e_from_test_url(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("AISCP_TEST_DATABASE_URL", _url("aiscp_test"))

    url = make_url(resolve_e2e_database_url())

    assert url.database == "aiscp_e2e"
    assert url.password == SECRET_PW
    assert url.host == "127.0.0.1"


def test_explicit_e2e_url_wins(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("AISCP_TEST_DATABASE_URL", _url("aiscp_test"))
    clean_env.setenv("AISCP_E2E_DATABASE_URL", _url("other_e2e"))

    assert make_url(resolve_e2e_database_url()).database == "other_e2e"


@pytest.mark.parametrize("database", ["aiscp", "aiscp_test", "aiscp_e2e_copy"])
def test_refuses_explicit_url_not_ending_in_e2e(
    clean_env: pytest.MonkeyPatch, database: str
) -> None:
    clean_env.setenv("AISCP_E2E_DATABASE_URL", _url(database))
    with pytest.raises(E2EDatabaseUrlError, match="_e2e") as excinfo:
        resolve_e2e_database_url()
    assert SECRET_PW not in str(excinfo.value)


def test_refuses_to_derive_from_non_test_url(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("AISCP_TEST_DATABASE_URL", _url("aiscp"))
    with pytest.raises(E2EDatabaseUrlError, match="_test") as excinfo:
        resolve_e2e_database_url()
    assert SECRET_PW not in str(excinfo.value)


def test_invalid_url_message_hides_value(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("AISCP_E2E_DATABASE_URL", f"not a url {SECRET_PW}")
    with pytest.raises(E2EDatabaseUrlError) as excinfo:
        resolve_e2e_database_url()
    assert SECRET_PW not in str(excinfo.value)


def test_reads_the_test_url_from_the_env_file(
    clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / "backend.env"
    env_file.write_text(f"AISCP_TEST_DATABASE_URL={_url('aiscp_test')}\n", encoding="utf-8")
    clean_env.setenv("AISCP_ENV_FILE", str(env_file))

    assert make_url(resolve_e2e_database_url()).database == "aiscp_e2e"


def test_main_requires_separator(
    clean_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["echo"]) == 2
    assert "usage" in capsys.readouterr().err


def test_main_refuses_unsafe_url_without_running(
    clean_env: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_env.setenv("AISCP_E2E_DATABASE_URL", _url("aiscp"))
    marker = tmp_path / "ran"

    code = main(["--", sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"])

    out, err = capsys.readouterr()
    assert code == 2
    assert not marker.exists()
    assert SECRET_PW not in out + err


def test_main_injects_url_into_child_env_and_returns_its_code(
    clean_env: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    clean_env.setenv("AISCP_TEST_DATABASE_URL", _url("aiscp_test"))
    clean_env.setenv("AISCP_DATABASE_URL", _url("aiscp"))
    out_file = tmp_path / "seen.txt"
    script = (
        "import os, sys\n"
        f"open({str(out_file)!r}, 'w', encoding='utf-8').write(\n"
        "    os.environ['AISCP_DATABASE_URL'] + '|' + os.environ['AISCP_MIGRATION_DATABASE_URL']\n"
        ")\n"
        "sys.exit(7)\n"
    )

    code = main(["--", sys.executable, "-c", script])

    out, err = capfd.readouterr()
    assert code == 7
    app_url, migration_url = out_file.read_text(encoding="utf-8").split("|")
    assert make_url(app_url).database == "aiscp_e2e"
    assert make_url(migration_url).database == "aiscp_e2e"
    assert SECRET_PW not in out + err


def test_main_runs_a_leading_python_with_this_interpreter(
    clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clean_env.setenv("AISCP_TEST_DATABASE_URL", _url("aiscp_test"))
    out_file = tmp_path / "exe.txt"
    script = f"import sys; open({str(out_file)!r}, 'w', encoding='utf-8').write(sys.executable)"

    assert main(["--", "python", "-c", script]) == 0

    assert Path(out_file.read_text(encoding="utf-8")).resolve() == Path(sys.executable).resolve()
