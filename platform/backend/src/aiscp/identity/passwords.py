"""Password hashing (argon2id) and the admin password policy (D-13, D-14).

Nothing in this module logs or echoes its arguments: error messages are fixed strings.
"""

import threading
from typing import Final

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD_LENGTH: Final = 12

# Common passwords that satisfy the length rule. Compared case-insensitively.
DENY_LIST: Final[frozenset[str]] = frozenset(
    {
        "password1234",
        "password12345",
        "password123456",
        "passwordpassword",
        "changeme1234",
        "changeme12345",
        "admin1234567",
        "administrator",
        "adminadmin123",
        "qwertyuiop12",
        "qwertyuiop123",
        "qwerty123456",
        "123456789012",
        "1234567890123",
        "111111111111",
        "000000000000",
        "letmein12345",
        "welcome12345",
        "iloveyou1234",
        "abc123456789",
        "abcdefghijkl",
        "aiscpadmin123",
        "securitysecurity",
    }
)

# argon2-cffi defaults: argon2id with the RFC 9106 low-memory profile.
_hasher: Final = PasswordHasher()

_dummy_hash: str | None = None
_dummy_lock: Final = threading.Lock()


class WeakPasswordError(ValueError):
    """The password does not meet the policy. The message never contains the password."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return whether ``password`` matches ``password_hash``. Never raises on a mismatch."""
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError, InvalidHashError:
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the hash was produced with parameters other than the current ones."""
    return _hasher.check_needs_rehash(password_hash)


def _get_dummy_hash() -> str:
    global _dummy_hash
    with _dummy_lock:
        if _dummy_hash is None:
            _dummy_hash = _hasher.hash("aiscp-dummy-password-for-timing-equalisation")
        return _dummy_hash


def dummy_verify() -> None:
    """Run a real argon2 verify that always fails, so unknown accounts cost the same time."""
    verify_password(_get_dummy_hash(), "not-the-dummy-password")


def validate_password_policy(password: str, email: str) -> None:
    """Raise ``WeakPasswordError`` unless ``password`` satisfies the admin password policy."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    lowered = password.lower()
    if lowered in DENY_LIST:
        raise WeakPasswordError("Password is too common; choose a different one.")
    local_part = email.strip().partition("@")[0].lower()
    if local_part and lowered == local_part:
        raise WeakPasswordError("Password must not be the same as the email address name.")
