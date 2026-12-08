"""Session token and CSRF token primitives."""

import base64
import hashlib
import hmac

from aiscp.identity.tokens import csrf_matches, derive_csrf_token, hash_token, new_session_token

SECRET_A = "a" * 48
SECRET_B = "b" * 48


def test_new_session_tokens_are_long_and_unique() -> None:
    tokens = {new_session_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(token) >= 43 for token in tokens)


def test_hash_token_is_deterministic_sha256() -> None:
    raw = new_session_token()
    digest = hash_token(raw)
    assert isinstance(digest, bytes)
    assert len(digest) == 32
    assert digest == hash_token(raw)
    assert digest == hashlib.sha256(raw.encode()).digest()
    assert hash_token(new_session_token()) != digest


def test_derive_csrf_token_is_hmac_over_prefixed_token() -> None:
    raw = new_session_token()
    expected = (
        base64.urlsafe_b64encode(
            hmac.new(SECRET_A.encode(), b"csrf|" + raw.encode(), hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode()
    )
    assert derive_csrf_token(SECRET_A, raw) == expected


def test_derive_csrf_token_differs_per_token_and_per_secret() -> None:
    raw_1 = new_session_token()
    raw_2 = new_session_token()
    assert derive_csrf_token(SECRET_A, raw_1) == derive_csrf_token(SECRET_A, raw_1)
    assert derive_csrf_token(SECRET_A, raw_1) != derive_csrf_token(SECRET_A, raw_2)
    assert derive_csrf_token(SECRET_A, raw_1) != derive_csrf_token(SECRET_B, raw_1)
    assert raw_1 not in derive_csrf_token(SECRET_A, raw_1)


def test_csrf_matches() -> None:
    token = derive_csrf_token(SECRET_A, new_session_token())
    other = derive_csrf_token(SECRET_A, new_session_token())
    assert csrf_matches(token, token) is True
    assert csrf_matches(token, other) is False
    assert csrf_matches(token, None) is False
    assert csrf_matches(token, "") is False
    assert csrf_matches("", "") is False
    assert csrf_matches(token, token + "x") is False
    assert csrf_matches(token, "é" * 10) is False
