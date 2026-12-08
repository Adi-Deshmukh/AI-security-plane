"""Settings request and response schemas (D-21, D-22, D-23).

Request and response models are separate classes. Response models have no field that could carry
a secret: credentials are described only by ``configured``, ``status`` and ``updated_at``.
Validation messages never include submitted secret values.
"""

import ipaddress
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from aiscp.core.redaction import redact_text
from aiscp.settings.models import MAX_FILE_SIZE_KB_MAX, MAX_FILE_SIZE_KB_MIN

CredentialKind = Literal["github_pat", "ai_api_key"]
CredentialStatus = Literal["ok", "undecryptable"]
ProviderName = Literal["openai", "anthropic", "gemini", "openai_compatible"]
SeverityName = Literal["info", "low", "medium", "high", "critical"]
ScannerCategory = Literal["sast", "secrets", "dependencies"]

CREDENTIAL_KINDS: Final[tuple[CredentialKind, ...]] = ("github_pat", "ai_api_key")
SCANNER_CATEGORIES: Final[tuple[ScannerCategory, ...]] = ("sast", "secrets", "dependencies")
MAX_SECRET_LENGTH: Final = 4096
MAX_BASE_URL_LENGTH: Final = 2048
MAX_EXCLUDED_GLOBS: Final = 50
LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})

DEFAULT_MIN_SEVERITY: Final[SeverityName] = "low"
DEFAULT_MAX_FILE_SIZE_KB: Final = 1024


def _mask_secret_inputs(data: Any, names: tuple[str, ...]) -> Any:
    """Wrap raw secret strings in ``SecretStr`` before field validation.

    Pydantic records each failing field's input in ``ValidationError.errors()``; wrapping first
    means that recorded input is the masked ``SecretStr`` and never the plaintext.
    """
    if isinstance(data, Mapping):
        masked = dict(data)
        for name in names:
            if isinstance(masked.get(name), str):
                masked[name] = SecretStr(masked[name])
        return masked
    return data


def _strip_secret(value: SecretStr) -> SecretStr:
    """Strip surrounding whitespace; blank means "leave unchanged" and is valid."""
    stripped = value.get_secret_value().strip()
    if len(stripped) > MAX_SECRET_LENGTH:
        raise ValueError(f"must be at most {MAX_SECRET_LENGTH} characters")
    # Secrets are sent as HTTP header values: reject anything else when saved (WR-09). The
    # message is fixed and never names the offending character or its position.
    if not all("!" <= ch <= "~" for ch in stripped):
        raise ValueError("must contain only printable ASCII characters without spaces")
    return SecretStr(stripped)


_NUMERIC_LABEL = re.compile(r"^(?:0x[0-9a-f]*|[0-9]+)$")


def _check_base_url_host(host: str) -> None:
    """Reject IP-literal hosts outside loopback/global unicast, and obfuscated numeric hosts.

    This only inspects the literal host. A hostname that *resolves* to a private, link-local or
    metadata address is not caught here: TODO(outbound AI client) re-check every resolved address
    (and every redirect) at connect time before the decrypted key is sent (review BE-WR-03).
    """
    literal = host.removesuffix(".")
    try:
        ip = ipaddress.ip_address(literal)
    except ValueError:
        # "2852039166", "0xa9.0xfe.0xa9.0xfe", "0251.0376.0251.0376", "169.254.43518": resolvers
        # treat these as IPv4 addresses, so they would bypass the literal check above.
        if all(_NUMERIC_LABEL.match(label) for label in literal.split(".")):
            raise ValueError("must use a hostname or a canonical IP address") from None
        return
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return
    if not ip.is_global or ip.is_multicast:
        raise ValueError(
            "must not point at a private, link-local, metadata or otherwise non-public address"
        )


def validate_base_url(url: str) -> str:
    """https to a public or loopback host, or http to a loopback host only.

    Rejected: userinfo, query strings (a key-in-URL would be stored and echoed in plaintext,
    review BE-WR-04), fragments, whitespace, and IP-literal hosts in private, link-local
    (incl. 169.254.169.254 metadata), shared, unspecified or multicast ranges (BE-WR-03).
    """
    if len(url) > MAX_BASE_URL_LENGTH:
        raise ValueError(f"must be at most {MAX_BASE_URL_LENGTH} characters")
    if any(ch.isspace() or not ch.isprintable() for ch in url):
        raise ValueError("must not contain whitespace or control characters")
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError for a malformed or out-of-range port
    except ValueError:
        raise ValueError("must be a valid URL") from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        raise ValueError("must be an http(s) URL with a host")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("must not contain credentials")
    if parts.fragment or url.endswith("#"):
        raise ValueError("must not contain a fragment")
    if parts.query or "?" in url:
        raise ValueError("must not contain a query string; put API keys in the api_key field")
    if redact_text(url) != url:
        raise ValueError("must not contain credentials")
    _check_base_url_host(host)
    if scheme == "http" and host not in LOOPBACK_HOSTS:
        raise ValueError("http is only allowed for localhost, 127.0.0.1 or ::1; use https")
    return url


# --- Requests ------------------------------------------------------------------------------


class CredentialPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: SecretStr

    @model_validator(mode="before")
    @classmethod
    def _mask_inputs(cls, data: Any) -> Any:
        return _mask_secret_inputs(data, ("value",))

    @field_validator("value")
    @classmethod
    def _check_value(cls, value: SecretStr) -> SecretStr:
        return _strip_secret(value)


class AIProviderConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderName
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    base_url: str | None = None
    api_key: SecretStr | None = None

    @model_validator(mode="before")
    @classmethod
    def _mask_inputs(cls, data: Any) -> Any:
        return _mask_secret_inputs(data, ("api_key",))

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return validate_base_url(value)

    @field_validator("api_key")
    @classmethod
    def _check_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        return None if value is None else _strip_secret(value)

    @model_validator(mode="after")
    def _compatible_requires_base_url(self) -> AIProviderConfigUpdate:
        if self.provider == "openai_compatible" and self.base_url is None:
            raise ValueError("base_url is required for openai_compatible providers")
        return self


def _check_glob(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


ExcludedGlob = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class ScanningPreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_severity: SeverityName
    enabled_categories: list[ScannerCategory]
    excluded_globs: Annotated[list[ExcludedGlob], Field(max_length=MAX_EXCLUDED_GLOBS)]
    max_file_size_kb: Annotated[int, Field(ge=MAX_FILE_SIZE_KB_MIN, le=MAX_FILE_SIZE_KB_MAX)]

    @field_validator("enabled_categories")
    @classmethod
    def _unique_categories(cls, value: list[ScannerCategory]) -> list[ScannerCategory]:
        if len(set(value)) != len(value):
            raise ValueError("categories must be unique")
        return value

    @field_validator("excluded_globs")
    @classmethod
    def _check_globs(cls, value: list[str]) -> list[str]:
        return [_check_glob(glob) for glob in value]


# --- Responses -----------------------------------------------------------------------------


class CredentialMetadata(BaseModel):
    kind: CredentialKind
    configured: bool
    status: CredentialStatus | None
    updated_at: datetime | None


class AIProviderConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    provider: ProviderName
    model: str
    base_url: str | None
    updated_at: datetime


class ScanningPreferencesOut(BaseModel):
    min_severity: SeverityName
    enabled_categories: list[ScannerCategory]
    excluded_globs: list[str]
    max_file_size_kb: int
    customized: bool
    updated_at: datetime | None


class SettingsOverview(BaseModel):
    github: CredentialMetadata
    ai_api_key: CredentialMetadata
    ai_provider: AIProviderConfigOut | None
    scanning: ScanningPreferencesOut
