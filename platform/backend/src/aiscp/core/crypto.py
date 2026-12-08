"""Secret encryption at rest: AES-256-GCM over the configured key ring (D-19, D-24).

Every secret is sealed with the ring's active key and a fresh random 96-bit nonce. The associated
data binds the ciphertext to ``organization_id|kind|row_id``, so a ciphertext copied into another
row, kind or organization fails authentication instead of yielding the wrong credential.

Any failure to open a sealed secret (unknown key id, wrong key, tampered nonce/ciphertext/tag,
mismatched AAD) raises ``UndecryptableError`` with a fixed message. Nothing in this module ever
puts key material, plaintext or ciphertext into a message or ``repr``.
"""

import os
import uuid
from dataclasses import dataclass
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from aiscp.core.config import KeyRing

NONCE_LENGTH: Final = 12


class UndecryptableError(Exception):
    """A stored secret cannot be opened with the configured key ring."""

    MESSAGE: Final = "Stored secret cannot be decrypted with the configured key ring."

    def __init__(self) -> None:
        super().__init__(self.MESSAGE)


@dataclass(frozen=True, repr=False)
class Sealed:
    """An encrypted secret as stored in a row. ``repr`` shows the key id and lengths only."""

    key_id: str
    nonce: bytes
    ciphertext: bytes

    def __repr__(self) -> str:
        return (
            f"Sealed(key_id={self.key_id!r}, nonce_len={len(self.nonce)}, "
            f"ciphertext_len={len(self.ciphertext)})"
        )

    __str__ = __repr__


def build_aad(organization_id: uuid.UUID, kind: str, row_id: uuid.UUID) -> bytes:
    """Associated data binding a ciphertext to its organization, credential kind and row."""
    return f"{organization_id}|{kind}|{row_id}".encode()


class SecretBox:
    """Encrypt with the active key; decrypt with whichever key the sealed value names."""

    def __init__(self, key_ring: KeyRing) -> None:
        self._key_ring = key_ring

    def __repr__(self) -> str:
        return f"SecretBox(active_key_id={self._key_ring.active_key_id!r})"

    __str__ = __repr__

    def encrypt(self, plaintext: str, aad: bytes) -> Sealed:
        key_id = self._key_ring.active_key_id
        nonce = os.urandom(NONCE_LENGTH)
        ciphertext = AESGCM(self._key_ring.active_key).encrypt(nonce, plaintext.encode(), aad)
        return Sealed(key_id=key_id, nonce=nonce, ciphertext=ciphertext)

    def decrypt(self, sealed: Sealed, aad: bytes) -> str:
        """Return the plaintext.

        Raises:
            UndecryptableError: unknown key id, malformed nonce, or failed authentication.
        """
        key = self._key_ring.keys.get(sealed.key_id)
        if key is None or len(sealed.nonce) != NONCE_LENGTH:
            raise UndecryptableError
        try:
            plaintext = AESGCM(key).decrypt(sealed.nonce, sealed.ciphertext, aad)
        except InvalidTag:
            raise UndecryptableError from None
        try:
            return plaintext.decode()
        except UnicodeDecodeError:
            raise UndecryptableError from None
