"""Fail-fast configuration tests (D-09, PLAT-02, PLAT-03).

Every error must name the offending setting and must never contain the offending value.
"""

import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest

from aiscp.core.config import ConfigError, KeyRing, load_settings
from tests.conftest import generate_key_b64

CANARY = "CANARYxyz"
REQUIRED = [
    "AISCP_DATABASE_URL",
    "AISCP_ENCRYPTION_KEYS",
    "AISCP_ACTIVE_KEY_ID",
    "AISCP_SESSION_SECRET",
]


def _load_error() -> ConfigError:
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    return excinfo.value


def _assert_no_leak(err: ConfigError, *values: str) -> None:
    text = f"{err!s}\n{err!r}"
    for value in values:
        assert value not in text


def test_valid_env_loads(valid_env: dict[str, str]) -> None:
    settings = load_settings()
    assert settings.env == "test"
    assert settings.active_key_id == "k1"
    assert settings.allowed_origins == ["http://localhost:3000"]
    assert settings.session_cookie_name == "aiscp_session"
    assert settings.cookie_secure is False


@pytest.mark.parametrize("name", REQUIRED)
def test_missing_required_setting_is_named(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.delenv(name)
    err = _load_error()
    assert name in str(err)


@pytest.mark.parametrize(
    "keys",
    [
        pytest.param(CANARY, id="no-colon"),
        pytest.param(f"k1:{CANARY}!!", id="bad-base64"),
        pytest.param(
            "k1:" + base64.b64encode(CANARY.encode() * 2).decode(), id="wrong-length"
        ),
        pytest.param(f"{CANARY}!:{generate_key_b64()}", id="bad-kid"),
        pytest.param("x" * 17 + f":{generate_key_b64()}", id="kid-too-long"),
        pytest.param(f"k1:{generate_key_b64()},k1:{generate_key_b64()}", id="duplicate-kid"),
        pytest.param("", id="empty"),
    ],
)
def test_malformed_key_ring_is_rejected_without_leaking(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, keys: str
) -> None:
    monkeypatch.setenv("AISCP_ENCRYPTION_KEYS", keys)
    err = _load_error()
    assert "AISCP_ENCRYPTION_KEYS" in str(err)
    _assert_no_leak(err, CANARY)
    for part in keys.replace(",", ":").split(":"):
        if len(part) >= 8:
            _assert_no_leak(err, part)


def test_active_key_id_must_exist_in_ring(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_ACTIVE_KEY_ID", "k9")
    err = _load_error()
    assert "AISCP_ACTIVE_KEY_ID" in str(err)


def test_short_session_secret_is_rejected(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = CANARY + "short"
    monkeypatch.setenv("AISCP_SESSION_SECRET", secret)
    err = _load_error()
    assert "AISCP_SESSION_SECRET" in str(err)
    _assert_no_leak(err, secret)


def test_session_secret_must_differ_from_encryption_keys(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    key = valid_env["AISCP_ENCRYPTION_KEYS"].split(",")[1].split(":", 1)[1]
    monkeypatch.setenv("AISCP_SESSION_SECRET", key)
    err = _load_error()
    assert "AISCP_SESSION_SECRET" in str(err)
    _assert_no_leak(err, key)


@pytest.mark.parametrize(
    "url",
    [
        f"postgresql://u:{CANARY}@127.0.0.1:5432/aiscp",
        f"sqlite:///{CANARY}.db",
        f"postgresql+psycopg2://u:{CANARY}@127.0.0.1/aiscp",
    ],
)
def test_database_url_requires_psycopg3_driver(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("AISCP_DATABASE_URL", url)
    err = _load_error()
    assert "AISCP_DATABASE_URL" in str(err)
    _assert_no_leak(err, CANARY)


def test_test_database_name_must_end_in_test(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "AISCP_TEST_DATABASE_URL", f"postgresql+psycopg://u:{CANARY}@127.0.0.1:5432/aiscp"
    )
    err = _load_error()
    assert "AISCP_TEST_DATABASE_URL" in str(err)
    _assert_no_leak(err, CANARY)


def test_test_database_url_is_optional(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AISCP_TEST_DATABASE_URL")
    assert load_settings().test_database_url is None


def test_allowed_origins_parse_comma_separated_list(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_ALLOWED_ORIGINS", "http://localhost:3000, https://x.example")
    assert load_settings().allowed_origins == ["http://localhost:3000", "https://x.example"]


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:3000/path",
        "localhost:3000",
        "*",
        "ftp://x.example",
        "https://x.example?q=1",
        "https://user@x.example",
        "",
    ],
)
def test_allowed_origins_reject_non_origin_entries(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv("AISCP_ALLOWED_ORIGINS", origin)
    err = _load_error()
    assert "AISCP_ALLOWED_ORIGINS" in str(err)


def test_production_requires_secure_cookie(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_ENV", "production")
    monkeypatch.setenv("AISCP_COOKIE_SECURE", "false")
    err = _load_error()
    assert "AISCP_COOKIE_SECURE" in str(err)


def test_production_with_secure_cookie_loads(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_ENV", "production")
    monkeypatch.setenv("AISCP_COOKIE_SECURE", "true")
    assert load_settings().cookie_secure is True


def test_missing_env_file_is_named(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AISCP_ENV_FILE", str(tmp_path / "missing.env"))
    err = _load_error()
    assert "AISCP_ENV_FILE" in str(err)


def test_env_file_is_read(
    clean_env: pytest.MonkeyPatch, valid_env: dict[str, str], tmp_path: Path
) -> None:
    env_file = tmp_path / "backend.env"
    lines = [f"{name}={value}" for name, value in valid_env.items()]
    lines.append("POSTGRES_PASSWORD=ignored-by-backend")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for name in valid_env:
        clean_env.delenv(name)
    clean_env.setenv("AISCP_ENV_FILE", str(env_file))
    settings = load_settings()
    assert settings.active_key_id == "k1"
    assert settings.session_secret.get_secret_value() == valid_env["AISCP_SESSION_SECRET"]


def test_repr_never_contains_secret_values(valid_env: dict[str, str]) -> None:
    settings = load_settings()
    ring = settings.key_ring()
    text = f"{settings!r}\n{settings!s}\n{ring!r}\n{ring!s}"
    assert valid_env["AISCP_SESSION_SECRET"] not in text
    assert "pw@" not in text
    for entry in valid_env["AISCP_ENCRYPTION_KEYS"].split(","):
        assert entry.split(":", 1)[1] not in text


def test_key_ring_exposes_decoded_keys(valid_env: dict[str, str]) -> None:
    settings = load_settings()
    ring = settings.key_ring()
    assert isinstance(ring, KeyRing)
    assert ring.active_key_id == "k1"
    assert set(ring.keys) == {"k1", "k0"}
    assert all(len(key) == 32 for key in ring.keys.values())
    expected = valid_env["AISCP_ENCRYPTION_KEYS"].split(",")[0].split(":", 1)[1]
    assert ring.active_key == base64.b64decode(expected)
    assert settings.key_ring() is ring
    with pytest.raises(TypeError):
        ring.keys["k2"] = b"x" * 32  # type: ignore[index]


def _run_cli(env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.upper().startswith("AISCP_")}
    base.update(env)
    base["PYTHONUTF8"] = "1"
    return subprocess.run(  # noqa: S603 - fixed argv built from sys.executable
        [sys.executable, "-m", "aiscp.cli", "check-config"],
        env=base,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_cli_check_config_fails_with_exit_2_without_leaking(
    valid_env: dict[str, str], tmp_path: Path
) -> None:
    env = dict(valid_env)
    del env["AISCP_ACTIVE_KEY_ID"]
    env["AISCP_SESSION_SECRET"] = CANARY + "-" + generate_key_b64()
    result = _run_cli(env, tmp_path)
    assert result.returncode == 2
    assert "AISCP_ACTIVE_KEY_ID" in result.stderr
    assert "Traceback" not in result.stderr
    combined = result.stdout + result.stderr
    assert CANARY not in combined
    for entry in env["AISCP_ENCRYPTION_KEYS"].split(","):
        assert entry.split(":", 1)[1] not in combined


def test_cli_check_config_succeeds(valid_env: dict[str, str], tmp_path: Path) -> None:
    result = _run_cli(dict(valid_env), tmp_path)
    assert result.returncode == 0, result.stderr
    assert "configuration OK" in result.stdout
