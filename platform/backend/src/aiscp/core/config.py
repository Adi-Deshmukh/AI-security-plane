"""Typed, fail-fast application configuration (D-09).

Settings are read from ``AISCP_*`` environment variables and, when ``AISCP_ENV_FILE`` is set,
from that env file (which lives outside the repository). Validation errors name the setting
and never include the offending value.
"""

import base64
import binascii
import hmac
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    AnyHttpUrl,
    Field,
    PrivateAttr,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict, SettingsError

ENV_PREFIX = "AISCP_"
ENV_FILE_VAR = "AISCP_ENV_FILE"
DB_URL_PREFIX = "postgresql+psycopg://"
KEY_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,16}")
KEY_LENGTH = 32
MIN_SESSION_SECRET_LENGTH = 32


class ConfigError(Exception):
    """Configuration is missing or invalid. Messages never contain setting values."""


@dataclass(frozen=True, repr=False)
class KeyRing:
    """Decoded AES-256 key ring. ``repr`` lists key ids only."""

    keys: Mapping[str, bytes]
    active_key_id: str

    @property
    def active_key(self) -> bytes:
        return self.keys[self.active_key_id]

    def __repr__(self) -> str:
        return f"KeyRing(key_ids={sorted(self.keys)!r}, active_key_id={self.active_key_id!r})"

    __str__ = __repr__


def parse_key_ring(text: str) -> dict[str, bytes]:
    """Parse ``kid:base64(32 bytes)[,kid:...]``. Errors never interpolate the input."""
    entries = [entry.strip() for entry in text.split(",")]
    if not text.strip() or any(not entry for entry in entries):
        raise ValueError("must be a non-empty comma-separated list of kid:base64key entries")
    keys: dict[str, bytes] = {}
    for position, entry in enumerate(entries, start=1):
        kid, sep, encoded = entry.partition(":")
        if not sep:
            raise ValueError(f"entry {position} must have the form kid:base64key")
        if not KEY_ID_PATTERN.fullmatch(kid):
            raise ValueError(f"entry {position} key id must match ^[A-Za-z0-9_-]{{1,16}}$")
        try:
            key = base64.b64decode(encoded, validate=True)
        except binascii.Error, ValueError:
            raise ValueError(f"entry {position} key is not valid base64") from None
        if len(key) != KEY_LENGTH:
            raise ValueError(f"entry {position} key must decode to exactly {KEY_LENGTH} bytes")
        if kid in keys:
            raise ValueError(f"entry {position} duplicates an earlier key id")
        keys[kid] = key
    return keys


def _split_csv(value: Any) -> Any:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",")]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", case_sensitive=False)

    env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    test_database_url: SecretStr | None = None
    encryption_keys: SecretStr
    active_key_id: str
    session_secret: SecretStr
    session_cookie_name: str = "aiscp_session"
    cookie_secure: bool = False
    session_idle_minutes: int = 720
    session_absolute_days: int = 7
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1"]
    log_level: str = "INFO"
    log_json: bool = True
    lockout_threshold: int = 5
    lockout_window_minutes: int = 15
    lockout_duration_minutes: int = 15
    worker_poll_interval_seconds: Annotated[float, Field(ge=0.1, le=60.0)] = 2.0
    scan_lease_seconds: Annotated[int, Field(ge=10, le=600)] = 60
    scan_timeout_seconds: Annotated[int, Field(ge=30, le=7200)] = 900
    scan_max_attempts: Annotated[int, Field(ge=1, le=10)] = 3
    git_timeout_seconds: Annotated[int, Field(ge=10, le=3600)] = 300
    scan_max_repo_mb: Annotated[int, Field(ge=1, le=10240)] = 500
    scan_max_files: Annotated[int, Field(ge=1, le=200000)] = 20000
    # AI stage of the hybrid scanner (quick task 261209-0o7, ADR 0007).
    scan_ai_max_files: Annotated[int, Field(ge=1, le=5000)] = 200
    scan_ai_max_file_chars: Annotated[int, Field(ge=1000, le=400000)] = 60000
    scan_ai_request_timeout_seconds: Annotated[int, Field(ge=5, le=600)] = 120
    scan_ai_max_retries: Annotated[int, Field(ge=0, le=5)] = 2
    scan_ai_concurrency: Annotated[int, Field(ge=1, le=16)] = 4
    scan_workdir_root: Path | None = None
    scan_clone_source_override_dir: Path | None = None
    scan_test_hold_seconds: Annotated[float, Field(ge=0.0, le=30.0)] = 0.0
    # TEST ONLY: deterministic fake remediation provider for E2E; guarded like the override dir.
    remediation_test_fake_llm: bool = False
    # AI remediation (Phase 4, ADR 0008)
    remediation_context_lines: Annotated[int, Field(ge=5, le=50)] = 20
    remediation_max_finding_span_lines: Annotated[int, Field(ge=1, le=200)] = 40
    remediation_max_attempts_per_finding: Annotated[int, Field(ge=1, le=20)] = 5
    # Auto-queue ceiling per completed scan (quick 261209-aut); highest severities first.
    remediation_auto_max_per_scan: Annotated[int, Field(ge=1, le=500)] = 25
    # Quick 261209-u41: auto-accept a proposal whose static checks ALL passed (no FAILED and no
    # NOT_APPLICABLE) and open its pull request. Merging still needs an operator click.
    remediation_auto_publish: bool = True
    # Quick 261210-0z1: the worker retries a failed automatic PR publish with backoff.
    remediation_auto_publish_max_attempts: Annotated[int, Field(ge=1, le=20)] = 5
    remediation_auto_publish_sweep_seconds: Annotated[int, Field(ge=5, le=3600)] = 60
    # Quick 261210-1uq: public base URL (a tunnel to this API) that the GitHub Actions push
    # trigger calls, and whether the worker installs the workflow after the first full scan.
    public_base_url: AnyHttpUrl | None = None
    ci_auto_install: bool = True
    remediation_max_changed_lines: Annotated[int, Field(ge=1, le=400)] = 60
    remediation_max_replacement_bytes: Annotated[int, Field(ge=64, le=65536)] = 8192
    remediation_max_file_bytes: Annotated[int, Field(ge=1024, le=2000000)] = 1000000
    remediation_max_diff_bytes: Annotated[int, Field(ge=1024, le=262144)] = 65536
    remediation_timeout_seconds: Annotated[int, Field(ge=60, le=1800)] = 300
    remediation_ai_request_timeout_seconds: Annotated[int, Field(ge=5, le=600)] = 120
    remediation_lease_seconds: Annotated[int, Field(ge=10, le=600)] = 60
    remediation_max_job_attempts: Annotated[int, Field(ge=1, le=5)] = 2
    remediation_rescan_near_lines: Annotated[int, Field(ge=0, le=20)] = 3
    remediation_new_finding_fail_severity: Literal["info", "low", "medium", "high", "critical"] = (
        "low"
    )
    remediation_denied_paths: Annotated[list[str], NoDecode] = [
        ".git/**",
        ".github/workflows/**",
        ".gitlab-ci.yml",
        ".circleci/**",
        "Jenkinsfile",
        "azure-pipelines.yml",
        "**/package-lock.json",
        "**/yarn.lock",
        "**/pnpm-lock.yaml",
        "**/poetry.lock",
        "**/uv.lock",
        "**/Pipfile.lock",
        "**/Cargo.lock",
        "**/go.sum",
        "**/composer.lock",
        "**/Gemfile.lock",
    ]

    _key_ring: KeyRing | None = PrivateAttr(default=None)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(DB_URL_PREFIX):
            raise ValueError(f"must start with {DB_URL_PREFIX}")
        return value

    @field_validator("test_database_url")
    @classmethod
    def _check_test_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value()
        if not raw.startswith(DB_URL_PREFIX):
            raise ValueError(f"must start with {DB_URL_PREFIX}")
        try:
            db_name = urlsplit(raw).path.lstrip("/")
        except ValueError:
            raise ValueError("is not a valid URL") from None
        if not db_name.endswith("_test"):
            raise ValueError("database name must end in _test")
        return value

    @field_validator("encryption_keys")
    @classmethod
    def _check_encryption_keys(cls, value: SecretStr) -> SecretStr:
        parse_key_ring(value.get_secret_value())
        return value

    @field_validator("active_key_id")
    @classmethod
    def _check_active_key_id(cls, value: str, info: ValidationInfo) -> str:
        keys = info.data.get("encryption_keys")
        if isinstance(keys, SecretStr) and value not in parse_key_ring(keys.get_secret_value()):
            raise ValueError("must name a key id present in AISCP_ENCRYPTION_KEYS")
        return value

    @field_validator("session_secret")
    @classmethod
    def _check_session_secret(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < MIN_SESSION_SECRET_LENGTH:
            raise ValueError(f"must be at least {MIN_SESSION_SECRET_LENGTH} characters")
        keys = info.data.get("encryption_keys")
        if isinstance(keys, SecretStr):
            for entry in keys.get_secret_value().split(","):
                encoded = entry.strip().partition(":")[2]
                if hmac.compare_digest(raw.encode(), encoded.encode()):
                    raise ValueError("must differ from every AISCP_ENCRYPTION_KEYS key")
        return value

    @field_validator("cookie_secure")
    @classmethod
    def _check_cookie_secure(cls, value: bool, info: ValidationInfo) -> bool:
        if info.data.get("env") == "production" and not value:
            raise ValueError("must be true when AISCP_ENV=production")
        return value

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        return _split_csv(value)

    @field_validator("allowed_origins")
    @classmethod
    def _check_origins(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("must contain at least one origin")
        for position, origin in enumerate(value, start=1):
            message = f"entry {position} must be an origin of the form scheme://host[:port]"
            try:
                parts = urlsplit(origin)
                _ = parts.port
            except ValueError:
                raise ValueError(message) from None
            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.username is not None
                or parts.path
                or parts.query
                or parts.fragment
                or origin.endswith(("?", "#"))
            ):
                raise ValueError(message)
        return value

    @field_validator("public_base_url")
    @classmethod
    def _check_public_base_url(cls, value: AnyHttpUrl | None) -> AnyHttpUrl | None:
        if value is None:
            return None
        if (
            value.username is not None
            or value.password is not None
            or value.query is not None
            or value.fragment is not None
            or (value.path or "/") != "/"
        ):
            raise ValueError("must be of the form scheme://host[:port] with no path or query")
        return value

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: Any) -> Any:
        return _split_csv(value)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, value: list[str]) -> list[str]:
        if not value or any(not host for host in value):
            raise ValueError("must be a comma-separated list of non-empty host names")
        return value

    @field_validator("remediation_denied_paths", mode="before")
    @classmethod
    def _split_denied_paths(cls, value: Any) -> Any:
        return _split_csv(value)

    @field_validator("remediation_denied_paths")
    @classmethod
    def _check_denied_paths(cls, value: list[str]) -> list[str]:
        if any(not pattern for pattern in value):
            raise ValueError("must be a comma-separated list of non-empty path patterns")
        return value

    @field_validator("scan_workdir_root")
    @classmethod
    def _check_scan_workdir_root(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        if not value.is_absolute():
            raise ValueError("must be an absolute directory path")
        if any(part.lower().startswith("onedrive") for part in value.parts):
            raise ValueError("must not point inside a OneDrive-synced folder")
        if not value.is_dir():
            raise ValueError("must name an existing directory")
        return value

    @field_validator("scan_clone_source_override_dir")
    @classmethod
    def _check_override_dir_shape(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        if not value.is_absolute():
            raise ValueError("must be an absolute directory path")
        if not value.is_dir():
            raise ValueError("must name an existing directory")
        return value

    @model_validator(mode="after")
    def _check_ai_request_timeout(self) -> Settings:
        # One AI request must fit comfortably inside the scan; the AI stage also keeps a reserve
        # for persisting results (review CR-02).
        if self.scan_ai_request_timeout_seconds * 2 >= self.scan_timeout_seconds:
            raise ValueError(
                "scan_ai_request_timeout_seconds must be less than half of scan_timeout_seconds"
            )
        return self

    @model_validator(mode="after")
    def _check_remediation_budgets(self) -> Settings:
        # One AI request must fit inside the remediation job with a 30 s reserve for guards,
        # re-scan and persistence; a lease must expire before the job's own deadline.
        if self.remediation_ai_request_timeout_seconds >= self.remediation_timeout_seconds - 30:
            raise ValueError(
                "remediation_ai_request_timeout_seconds must be less than "
                "remediation_timeout_seconds - 30"
            )
        if self.remediation_lease_seconds >= self.remediation_timeout_seconds:
            raise ValueError(
                "remediation_lease_seconds must be less than remediation_timeout_seconds"
            )
        return self

    @model_validator(mode="after")
    def _check_test_only_scan_settings(self) -> Settings:
        override = self.scan_clone_source_override_dir
        hold = self.scan_test_hold_seconds
        fake_llm = self.remediation_test_fake_llm
        if override is None and hold == 0.0 and not fake_llm:
            return self
        try:
            db_name = urlsplit(self.database_url.get_secret_value()).path.lstrip("/")
        except ValueError:
            db_name = ""
        allowed_db = db_name.endswith(("_test", "_e2e"))
        if self.env == "production" or not allowed_db:
            if override is not None:
                raise ValueError(
                    "scan_clone_source_override_dir is a test-only setting and is not allowed "
                    "with this environment/database"
                )
            if fake_llm:
                raise ValueError(
                    "remediation_test_fake_llm is a test-only setting and is not allowed with "
                    "this environment/database"
                )
            raise ValueError(
                "scan_test_hold_seconds is a test-only setting and is not allowed with this "
                "environment/database"
            )
        return self

    def key_ring(self) -> KeyRing:
        """Return the decoded key ring (parsed once, then cached)."""
        if self._key_ring is None:
            keys = parse_key_ring(self.encryption_keys.get_secret_value())
            self._key_ring = KeyRing(keys=MappingProxyType(keys), active_key_id=self.active_key_id)
        return self._key_ring

    def model_post_init(self, context: Any, /) -> None:
        self.key_ring()


def _format_validation_error(err: ValidationError) -> str:
    lines = []
    for detail in err.errors(include_input=False, include_url=False, include_context=False):
        loc = detail["loc"]
        name = f"{ENV_PREFIX}{str(loc[0]).upper()}" if loc else "configuration"
        lines.append(f"  {name}: {detail['msg']}")
    return "invalid configuration:\n" + "\n".join(lines)


def load_settings(**overrides: Any) -> Settings:
    """Build settings from the environment and ``AISCP_ENV_FILE``; raise ConfigError on error."""
    env_file = os.environ.get(ENV_FILE_VAR)
    if env_file is not None and not os.path.isfile(env_file):
        raise ConfigError(f"invalid configuration:\n  {ENV_FILE_VAR}: file does not exist")
    try:
        return Settings(_env_file=env_file, _env_file_encoding="utf-8", **overrides)
    except ValidationError as err:
        raise ConfigError(_format_validation_error(err)) from None
    except SettingsError as err:
        raise ConfigError(f"invalid configuration: {err}") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, loaded once."""
    return load_settings()
