"""SecretBox: AES-256-GCM over the configured key ring (D-19, D-24)."""

import os
import uuid
from types import MappingProxyType

import pytest

from aiscp.core.config import KeyRing
from aiscp.core.crypto import NONCE_LENGTH, Sealed, SecretBox, UndecryptableError, build_aad

ORG_ID = uuid.UUID("01970000-0000-7000-8000-000000000001")
OTHER_ORG_ID = uuid.UUID("01970000-0000-7000-8000-000000000002")
ROW_ID = uuid.UUID("01970000-0000-7000-8000-0000000000aa")
OTHER_ROW_ID = uuid.UUID("01970000-0000-7000-8000-0000000000bb")
CANARY = "ghp_CANARY_crypto_7f3a9c2e1b5d4f60"


def _ring(**keys: bytes) -> KeyRing:
    active = list(keys)[-1]
    return KeyRing(keys=MappingProxyType(dict(keys)), active_key_id=active)


def _aad(org: uuid.UUID = ORG_ID, kind: str = "github_pat", row: uuid.UUID = ROW_ID) -> bytes:
    return build_aad(org, kind, row)


def _flip(data: bytes, index: int = 0) -> bytes:
    mutable = bytearray(data)
    mutable[index] ^= 0x01
    return bytes(mutable)


@pytest.fixture
def k1() -> bytes:
    return os.urandom(32)


@pytest.fixture
def box(k1: bytes) -> SecretBox:
    return SecretBox(_ring(k1=k1))


def test_build_aad_format() -> None:
    assert build_aad(ORG_ID, "github_pat", ROW_ID) == f"{ORG_ID}|github_pat|{ROW_ID}".encode()


def test_round_trip_unicode(box: SecretBox) -> None:
    plaintext = "sk-ünïcødé-🔑-" + CANARY
    sealed = box.encrypt(plaintext, _aad())
    assert sealed.key_id == "k1"
    assert len(sealed.nonce) == NONCE_LENGTH == 12
    assert plaintext.encode() not in sealed.ciphertext
    assert sealed.ciphertext != plaintext.encode()
    assert box.decrypt(sealed, _aad()) == plaintext


def test_same_plaintext_gives_fresh_nonce_and_ciphertext(box: SecretBox) -> None:
    first = box.encrypt(CANARY, _aad())
    second = box.encrypt(CANARY, _aad())
    assert first.nonce != second.nonce
    assert first.ciphertext != second.ciphertext


def test_flipped_ciphertext_bit_is_undecryptable(box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    tampered = Sealed(sealed.key_id, sealed.nonce, _flip(sealed.ciphertext, 3))
    with pytest.raises(UndecryptableError):
        box.decrypt(tampered, _aad())


def test_flipped_tag_bit_is_undecryptable(box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    tampered = Sealed(sealed.key_id, sealed.nonce, _flip(sealed.ciphertext, -1))
    with pytest.raises(UndecryptableError):
        box.decrypt(tampered, _aad())


def test_flipped_nonce_bit_is_undecryptable(box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    tampered = Sealed(sealed.key_id, _flip(sealed.nonce), sealed.ciphertext)
    with pytest.raises(UndecryptableError):
        box.decrypt(tampered, _aad())


def test_wrong_length_nonce_is_undecryptable(box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    with pytest.raises(UndecryptableError):
        box.decrypt(Sealed(sealed.key_id, sealed.nonce[:8], sealed.ciphertext), _aad())


def test_empty_ciphertext_is_undecryptable(box: SecretBox) -> None:
    with pytest.raises(UndecryptableError):
        box.decrypt(Sealed("k1", os.urandom(12), b""), _aad())


@pytest.mark.parametrize(
    "other_aad",
    [
        build_aad(OTHER_ORG_ID, "github_pat", ROW_ID),
        build_aad(ORG_ID, "ai_api_key", ROW_ID),
        build_aad(ORG_ID, "github_pat", OTHER_ROW_ID),
    ],
    ids=["other-org", "other-kind", "other-row"],
)
def test_different_aad_is_undecryptable(box: SecretBox, other_aad: bytes) -> None:
    sealed = box.encrypt(CANARY, _aad())
    with pytest.raises(UndecryptableError):
        box.decrypt(sealed, other_aad)


def test_unknown_key_id_is_undecryptable_not_keyerror(box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    with pytest.raises(UndecryptableError) as excinfo:
        box.decrypt(Sealed("k9", sealed.nonce, sealed.ciphertext), _aad())
    assert not isinstance(excinfo.value, KeyError)
    # No KeyError (which would carry the requested key id lookup) chained or shown.
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None or excinfo.value.__suppress_context__


def test_wrong_key_material_is_undecryptable(k1: bytes) -> None:
    sealed = SecretBox(_ring(k1=k1)).encrypt(CANARY, _aad())
    other = SecretBox(_ring(k1=os.urandom(32)))
    with pytest.raises(UndecryptableError):
        other.decrypt(sealed, _aad())


def test_rotation_keeps_old_rows_and_uses_new_key(k1: bytes) -> None:
    old = SecretBox(_ring(k1=k1)).encrypt(CANARY, _aad())
    rotated = SecretBox(_ring(k1=k1, k2=os.urandom(32)))
    assert rotated.decrypt(old, _aad()) == CANARY
    fresh = rotated.encrypt(CANARY, _aad())
    assert fresh.key_id == "k2"
    assert rotated.decrypt(fresh, _aad()) == CANARY


def test_error_message_is_fixed() -> None:
    assert str(UndecryptableError()) == (
        "Stored secret cannot be decrypted with the configured key ring."
    )


def test_reprs_leak_no_key_or_plaintext(k1: bytes, box: SecretBox) -> None:
    sealed = box.encrypt(CANARY, _aad())
    with pytest.raises(UndecryptableError) as excinfo:
        box.decrypt(Sealed("k1", sealed.nonce, _flip(sealed.ciphertext)), _aad())

    error = excinfo.value
    texts = [str(box), repr(box), str(sealed), repr(sealed), str(error), repr(error)]
    forbidden = [
        CANARY,
        k1.hex(),
        repr(k1),
        sealed.ciphertext.hex(),
        repr(sealed.ciphertext),
        repr(sealed.nonce),
    ]
    for text in texts:
        for needle in forbidden:
            assert needle not in text
    assert "k1" in repr(sealed)
    assert "nonce_len=12" in repr(sealed)
