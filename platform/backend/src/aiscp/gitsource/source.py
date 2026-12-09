"""Clone source descriptors with strict URL and token validation."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path

from pydantic import SecretStr

from aiscp.providers.github.validation import validate_github_clone_url


class InvalidTokenError(ValueError):
    """Raised when a GitHub PAT fails format constraints without echoing the secret."""


@dataclass(frozen=True, slots=True, repr=False)
class CloneSource:
    """Immutable specification of a git remote and isolated credential material."""

    url: str
    auth_header: SecretStr | None = None
    allow_file_protocol: bool = False
    redact_values: tuple[SecretStr, ...] = ()

    def __repr__(self) -> str:
        header_state = "'***'" if self.auth_header is not None else "None"
        return (
            f"CloneSource(url={self.url!r}, auth_header={header_state}, "
            f"allow_file_protocol={self.allow_file_protocol!r})"
        )

    @classmethod
    def github(cls, clone_url: str, token: SecretStr) -> CloneSource:
        """Construct an HTTPS GitHub clone source with isolated HTTP Basic auth header."""
        validated_url = validate_github_clone_url(clone_url)
        raw_token = token.get_secret_value()
        if not raw_token or not all(0x21 <= ord(ch) <= 0x7E for ch in raw_token):
            raise InvalidTokenError(
                "GitHub token must be non-empty printable ASCII without whitespace."
            )
        creds = f"x-access-token:{raw_token}".encode("ascii")
        b64 = base64.b64encode(creds).decode("ascii")
        header = f"Authorization: Basic {b64}"
        return cls(
            url=validated_url,
            auth_header=SecretStr(header),
            allow_file_protocol=False,
            redact_values=(SecretStr(header), SecretStr(b64), SecretStr(raw_token)),
        )

    @classmethod
    def local_fixture(cls, bare_repo: Path) -> CloneSource:
        """Construct a local file:// clone source strictly for guarded tests."""
        if not bare_repo.is_absolute():
            raise ValueError("Local fixture path must be absolute.")
        resolved = bare_repo.resolve()
        if not resolved.is_dir():
            raise ValueError("Local fixture path must be an existing directory.")
        return cls(
            url=resolved.as_uri(),
            auth_header=None,
            allow_file_protocol=True,
            redact_values=(),
        )
