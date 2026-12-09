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
        pytest.param("k1:" + base64.b64encode(CANARY.encode() * 2).decode(), id="wrong-length"),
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
    return subprocess.run(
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


def test_worker_scan_defaults_and_bounds(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings()
    assert settings.worker_poll_interval_seconds == 2.0
    assert settings.scan_lease_seconds == 60
    assert settings.scan_timeout_seconds == 900
    assert settings.scan_max_attempts == 3
    assert settings.git_timeout_seconds == 300
    assert settings.scan_max_repo_mb == 500
    assert settings.scan_max_files == 20000
    assert settings.scan_workdir_root is None
    assert settings.scan_clone_source_override_dir is None
    assert settings.scan_test_hold_seconds == 0.0

    for var, bad_val in [
        ("AISCP_SCAN_LEASE_SECONDS", "5"),
        ("AISCP_SCAN_TIMEOUT_SECONDS", "10"),
        ("AISCP_SCAN_MAX_ATTEMPTS", "0"),
        ("AISCP_SCAN_MAX_FILES", "0"),
        ("AISCP_SCAN_TEST_HOLD_SECONDS", "31"),
    ]:
        monkeypatch.setenv(var, bad_val)
        err = _load_error()
        assert var in str(err)
        monkeypatch.delenv(var)


def test_scan_ai_settings_defaults_env_and_bounds(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Quick task 261209-0o7: AI stage limits of the hybrid scanner.
    settings = load_settings()
    assert settings.scan_ai_max_files == 200
    assert settings.scan_ai_max_file_chars == 60000
    assert settings.scan_ai_request_timeout_seconds == 120
    assert settings.scan_ai_max_retries == 2
    assert settings.scan_ai_concurrency == 4

    monkeypatch.setenv("AISCP_SCAN_AI_MAX_FILES", "25")
    monkeypatch.setenv("AISCP_SCAN_AI_CONCURRENCY", "2")
    loaded = load_settings()
    assert loaded.scan_ai_max_files == 25
    assert loaded.scan_ai_concurrency == 2
    monkeypatch.delenv("AISCP_SCAN_AI_MAX_FILES")
    monkeypatch.delenv("AISCP_SCAN_AI_CONCURRENCY")

    for var, bad_val in [
        ("AISCP_SCAN_AI_MAX_FILES", "0"),
        ("AISCP_SCAN_AI_MAX_FILES", "5001"),
        ("AISCP_SCAN_AI_MAX_FILE_CHARS", "999"),
        ("AISCP_SCAN_AI_REQUEST_TIMEOUT_SECONDS", "4"),
        ("AISCP_SCAN_AI_MAX_RETRIES", "6"),
        ("AISCP_SCAN_AI_CONCURRENCY", "17"),
    ]:
        monkeypatch.setenv(var, bad_val)
        err = _load_error()
        assert var in str(err)
        monkeypatch.delenv(var)


def test_ai_request_timeout_must_be_below_half_the_scan_timeout(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review CR-02: one AI request must fit inside the scan with room to persist results.
    monkeypatch.setenv("AISCP_SCAN_TIMEOUT_SECONDS", "240")
    monkeypatch.setenv("AISCP_SCAN_AI_REQUEST_TIMEOUT_SECONDS", "120")
    assert "scan_ai_request_timeout_seconds" in str(_load_error())

    monkeypatch.setenv("AISCP_SCAN_TIMEOUT_SECONDS", "241")
    assert load_settings().scan_ai_request_timeout_seconds == 120

    monkeypatch.setenv("AISCP_SCAN_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("AISCP_SCAN_AI_REQUEST_TIMEOUT_SECONDS", "14")
    assert load_settings().scan_timeout_seconds == 30


def test_scan_workdir_root_validation(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AISCP_SCAN_WORKDIR_ROOT", "relative/dir")
    assert "AISCP_SCAN_WORKDIR_ROOT" in str(_load_error())

    monkeypatch.setenv("AISCP_SCAN_WORKDIR_ROOT", str(tmp_path / "missing"))
    assert "AISCP_SCAN_WORKDIR_ROOT" in str(_load_error())

    onedrive_dir = tmp_path / "OneDrive" / "work"
    onedrive_dir.mkdir(parents=True)
    monkeypatch.setenv("AISCP_SCAN_WORKDIR_ROOT", str(onedrive_dir))
    assert "AISCP_SCAN_WORKDIR_ROOT" in str(_load_error())

    ok_dir = tmp_path / "scanwork"
    ok_dir.mkdir()
    monkeypatch.setenv("AISCP_SCAN_WORKDIR_ROOT", str(ok_dir))
    assert load_settings().scan_workdir_root == ok_dir


@pytest.mark.parametrize(
    ("env", "db_name"),
    [
        ("production", "aiscp_test"),
        ("development", "aiscp"),
        ("test", "aiscp"),
    ],
)
def test_test_only_scan_override_and_hold_rejected_outside_test_e2e_db(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: str,
    db_name: str,
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    secret_pw = "CANARYDBPASS999"
    monkeypatch.setenv("AISCP_ENV", env)
    if env == "production":
        monkeypatch.setenv("AISCP_COOKIE_SECURE", "true")
    monkeypatch.setenv(
        "AISCP_DATABASE_URL", f"postgresql+psycopg://u:{secret_pw}@127.0.0.1:5432/{db_name}"
    )

    monkeypatch.setenv("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR", str(fixtures))
    err1 = _load_error()
    _assert_no_leak(err1, secret_pw, "postgresql+psycopg://")
    monkeypatch.delenv("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR")

    monkeypatch.setenv("AISCP_SCAN_TEST_HOLD_SECONDS", "2.5")
    err2 = _load_error()
    _assert_no_leak(err2, secret_pw, "postgresql+psycopg://")
    monkeypatch.delenv("AISCP_SCAN_TEST_HOLD_SECONDS")

    monkeypatch.setenv("AISCP_REMEDIATION_TEST_FAKE_LLM", "true")
    err3 = _load_error()
    assert "remediation_test_fake_llm" in str(err3)
    _assert_no_leak(err3, secret_pw, "postgresql+psycopg://")


@pytest.mark.parametrize(
    ("env", "db_name"),
    [
        ("test", "aiscp_test"),
        ("development", "aiscp_e2e"),
    ],
)
def test_test_only_scan_override_and_hold_accepted_in_guarded_envs(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: str,
    db_name: str,
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    monkeypatch.setenv("AISCP_ENV", env)
    monkeypatch.setenv("AISCP_DATABASE_URL", f"postgresql+psycopg://u:pw@127.0.0.1:5432/{db_name}")
    monkeypatch.setenv("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR", str(fixtures))
    monkeypatch.setenv("AISCP_SCAN_TEST_HOLD_SECONDS", "5.0")
    monkeypatch.setenv("AISCP_REMEDIATION_TEST_FAKE_LLM", "true")

    loaded = load_settings()
    assert loaded.scan_clone_source_override_dir == fixtures
    assert loaded.scan_test_hold_seconds == 5.0
    assert loaded.remediation_test_fake_llm is True

    # Relative or missing override dir is still rejected
    monkeypatch.setenv("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR", "relative")
    assert "AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR" in str(_load_error())
    monkeypatch.setenv("AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR", str(tmp_path / "nope"))
    assert "AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR" in str(_load_error())


def test_remediation_settings_defaults_and_bounds(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Phase 4 (ADR 0008): AI remediation limits are config-driven and fail fast.
    settings = load_settings()
    assert settings.remediation_context_lines == 20
    assert settings.remediation_max_finding_span_lines == 40
    assert settings.remediation_max_attempts_per_finding == 5
    assert settings.remediation_auto_max_per_scan == 25
    assert settings.remediation_max_changed_lines == 60
    assert settings.remediation_max_replacement_bytes == 8192
    assert settings.remediation_max_file_bytes == 1000000
    assert settings.remediation_max_diff_bytes == 65536
    assert settings.remediation_timeout_seconds == 300
    assert settings.remediation_ai_request_timeout_seconds == 120
    assert settings.remediation_lease_seconds == 60
    assert settings.remediation_max_job_attempts == 2
    assert settings.remediation_rescan_near_lines == 3
    assert settings.remediation_new_finding_fail_severity == "low"
    assert ".github/workflows/**" in settings.remediation_denied_paths
    assert "**/uv.lock" in settings.remediation_denied_paths

    for var, bad_val in [
        ("AISCP_REMEDIATION_CONTEXT_LINES", "4"),
        ("AISCP_REMEDIATION_MAX_ATTEMPTS_PER_FINDING", "0"),
        ("AISCP_REMEDIATION_MAX_ATTEMPTS_PER_FINDING", "21"),
        ("AISCP_REMEDIATION_MAX_DIFF_BYTES", "262145"),
        ("AISCP_REMEDIATION_MAX_JOB_ATTEMPTS", "6"),
        ("AISCP_REMEDIATION_NEW_FINDING_FAIL_SEVERITY", "severe"),
    ]:
        monkeypatch.setenv(var, bad_val)
        err = _load_error()
        assert var in str(err)
        monkeypatch.delenv(var)


def test_remediation_denied_paths_parse_comma_separated_list(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_REMEDIATION_DENIED_PATHS", "a/**, b")
    assert load_settings().remediation_denied_paths == ["a/**", "b"]


def test_remediation_ai_request_timeout_must_leave_30s_reserve(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_REMEDIATION_TIMEOUT_SECONDS", "150")
    monkeypatch.setenv("AISCP_REMEDIATION_AI_REQUEST_TIMEOUT_SECONDS", "120")
    assert "remediation_ai_request_timeout_seconds" in str(_load_error())

    monkeypatch.setenv("AISCP_REMEDIATION_TIMEOUT_SECONDS", "151")
    assert load_settings().remediation_ai_request_timeout_seconds == 120


def test_remediation_lease_must_be_shorter_than_timeout(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AISCP_REMEDIATION_TIMEOUT_SECONDS", "60")
    monkeypatch.setenv("AISCP_REMEDIATION_AI_REQUEST_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("AISCP_REMEDIATION_LEASE_SECONDS", "60")
    assert "remediation_lease_seconds" in str(_load_error())

    monkeypatch.setenv("AISCP_REMEDIATION_LEASE_SECONDS", "59")
    assert load_settings().remediation_lease_seconds == 59


# -- public base URL for the CI push trigger (quick 261210-1uq) ---------------------------------


def test_public_base_url_defaults_to_none_and_auto_install_on(valid_env: dict[str, str]) -> None:
    settings = load_settings()
    assert settings.public_base_url is None
    assert settings.ci_auto_install is True


@pytest.mark.parametrize(
    "value", ["https://hooks.example.com", "https://hooks.example.com/", "http://127.0.0.1:8000"]
)
def test_public_base_url_accepts_origins(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("AISCP_PUBLIC_BASE_URL", value)
    assert load_settings().public_base_url is not None


@pytest.mark.parametrize(
    "value",
    [
        "https://hooks.example.com/api",
        "https://user:pw@hooks.example.com",
        "https://hooks.example.com/?q=1",
        "https://hooks.example.com/#frag",
        "ftp://hooks.example.com",
        "not a url",
    ],
)
def test_public_base_url_rejects_non_origins(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("AISCP_PUBLIC_BASE_URL", value)
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert "public_base_url" in str(excinfo.value).lower()
    assert "pw@" not in str(excinfo.value)
