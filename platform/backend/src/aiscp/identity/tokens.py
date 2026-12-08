"""Session token and CSRF token primitives (D-15, D-16).

The raw session token lives only in the client's cookie; the database stores ``hash_token(raw)``.
The CSRF token is derived from the raw token with the server's session secret, so it never needs
to be stored and cannot be computed from the database alone.
"""

import base64
import hashlib
import hmac
import secrets
from typing import Final

SESSION_TOKEN_BYTES: Final = 32
_CSRF_PREFIX: Final = b"csrf|"


def new_session_token() -> str:
    """A fresh 32-byte random token, URL-safe base64 encoded (43 characters)."""
    return secrets.token_urlsafe(SESSION_TOKEN_BYTES)


def hash_token(raw: str) -> bytes:
    """SHA-256 digest of the raw token (32 bytes); this is what the database stores."""
    return hashlib.sha256(raw.encode("utf-8")).digest()


def derive_csrf_token(session_secret: str, raw_token: str) -> str:
    """Per-session CSRF token: base64url(HMAC-SHA256(secret, b"csrf|" + raw)), unpadded."""
    digest = hmac.new(
        session_secret.encode("utf-8"), _CSRF_PREFIX + raw_token.encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def csrf_matches(expected: str, supplied: str | None) -> bool:
    """Constant-time comparison; missing or empty values never match."""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))
