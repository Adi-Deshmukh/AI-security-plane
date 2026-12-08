"""Password hashing (argon2id) and password policy."""

import secrets

import pytest
from argon2 import PasswordHasher

from aiscp.identity import passwords
from aiscp.identity.passwords import (
    WeakPasswordError,
    dummy_verify,
    hash_password,
    needs_rehash,
    validate_password_policy,
    verify_password,
)

GOOD_PASSWORD = "correct horse battery staple"


def test_hash_password_produces_argon2id() -> None:
    hashed = hash_password(GOOD_PASSWORD)
    assert hashed.startswith("$argon2id$")
    assert GOOD_PASSWORD not in hashed


def test_hashes_are_salted() -> None:
    assert hash_password(GOOD_PASSWORD) != hash_password(GOOD_PASSWORD)


def test_verify_password_true_for_match() -> None:
    assert verify_password(hash_password(GOOD_PASSWORD), GOOD_PASSWORD) is True


def test_verify_password_false_for_mismatch_without_raising() -> None:
    assert verify_password(hash_password(GOOD_PASSWORD), "wrong password!!") is False


def test_verify_password_false_for_invalid_hash_without_raising() -> None:
    assert verify_password("not-an-argon2-hash", GOOD_PASSWORD) is False
    assert verify_password("", GOOD_PASSWORD) is False


def test_needs_rehash_detects_weaker_parameters() -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(GOOD_PASSWORD)
    assert needs_rehash(weak) is True
    assert needs_rehash(hash_password(GOOD_PASSWORD)) is False


def test_dummy_verify_runs_a_real_verify(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    results: list[bool] = []
    real_verify = passwords.verify_password

    def spy(hash_: str, password: str) -> bool:
        calls.append(hash_)
        result = real_verify(hash_, password)
        results.append(result)
        return result

    monkeypatch.setattr(passwords, "verify_password", spy)
    dummy_verify()
    dummy_verify()
    assert len(calls) == 2
    # A real argon2 verification ran (and failed), not a short-circuit.
    assert results == [False, False]
    assert calls[0].startswith("$argon2id$")
    # The dummy hash is created once and reused.
    assert calls[0] == calls[1]


def test_policy_accepts_long_random_password() -> None:
    validate_password_policy(secrets.token_urlsafe(12)[:16], "admin@example.com")


@pytest.mark.parametrize("password", ["", "short", "elevenchars"])
def test_policy_rejects_short_passwords(password: str) -> None:
    with pytest.raises(WeakPasswordError) as excinfo:
        validate_password_policy(password, "admin@example.com")
    assert "12" in str(excinfo.value)
    if password:
        assert password not in str(excinfo.value)


@pytest.mark.parametrize(
    "password",
    [
        "password1234",
        "PASSWORD1234",
        "changeme1234",
        "admin1234567",
        "qwertyuiop12",
        "123456789012",
        "letmein12345",
        "Welcome12345",
    ],
)
def test_policy_rejects_deny_listed_passwords_case_insensitively(password: str) -> None:
    with pytest.raises(WeakPasswordError) as excinfo:
        validate_password_policy(password, "admin@example.com")
    assert password not in str(excinfo.value)
    assert password.lower() not in str(excinfo.value)


def test_policy_rejects_password_equal_to_email_local_part() -> None:
    with pytest.raises(WeakPasswordError) as excinfo:
        validate_password_policy("Jane.Doe.SecOps", "jane.doe.secops@example.com")
    assert "Jane.Doe.SecOps" not in str(excinfo.value)
    assert "email" in str(excinfo.value)


def test_deny_list_has_about_twenty_entries() -> None:
    assert len(passwords.DENY_LIST) >= 20
    assert all(entry == entry.lower() for entry in passwords.DENY_LIST)


def test_weak_password_error_is_value_error() -> None:
    assert issubclass(WeakPasswordError, ValueError)
