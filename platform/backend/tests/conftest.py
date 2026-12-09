"""Shared pytest fixtures.

Unit tests never read the real env file: ``clean_env`` strips every ``AISCP_*`` variable
(including ``AISCP_ENV_FILE``) and ``valid_env`` installs a complete in-memory configuration
with freshly generated keys.
"""

import base64
import os
import sys
from collections.abc import Iterator

import pytest

pytest_plugins = ["tests.fixtures_db"]


def generate_key_b64() -> str:
    """Return base64 text of 32 random bytes (an AES-256 key)."""
    return base64.b64encode(os.urandom(32)).decode("ascii")


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    """Undo ``configure_logging`` after each test.

    The configured handler holds the stream that was ``sys.stderr`` when it was built (often a
    capsys buffer that is closed after the test), so it must not leak into later tests.
    """
    yield
    module = sys.modules.get("aiscp.core.logging")
    if module is not None:
        module.reset_logging()


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in list(os.environ):
        if name.upper().startswith("AISCP_"):
            monkeypatch.delenv(name)
    return monkeypatch


@pytest.fixture
def valid_env(clean_env: pytest.MonkeyPatch) -> dict[str, str]:
    values = {
        "AISCP_ENV": "test",
        "AISCP_DATABASE_URL": "postgresql+psycopg://u:pw@127.0.0.1:5432/aiscp",
        "AISCP_TEST_DATABASE_URL": "postgresql+psycopg://u:pw@127.0.0.1:5432/aiscp_test",
        "AISCP_ENCRYPTION_KEYS": f"k1:{generate_key_b64()},k0:{generate_key_b64()}",
        "AISCP_ACTIVE_KEY_ID": "k1",
        "AISCP_SESSION_SECRET": generate_key_b64(),
        "AISCP_ALLOWED_ORIGINS": "http://localhost:3000",
        "AISCP_COOKIE_SECURE": "false",
        # Auto-publish talks to GitHub; tests opt in explicitly (quick 261209-u41).
        "AISCP_REMEDIATION_AUTO_PUBLISH": "false",
    }
    for name, value in values.items():
        clean_env.setenv(name, value)
    return values
