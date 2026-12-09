"""GitHub Actions secret operations for the push trigger (quick 261210-1uq).

GitHub requires Actions secrets to be encrypted client-side with the repository's libsodium
public key (a sealed box), so the plaintext never travels to GitHub in the clear and is never
logged here.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote

from nacl.exceptions import CryptoError
from nacl.public import PublicKey, SealedBox
from pydantic import SecretStr

from aiscp.providers.base import ProviderUnavailableError
from aiscp.providers.github.pulls import GitHubPullClient

_PUBLIC_KEY_BYTES = 32


@dataclass(frozen=True, slots=True)
class ActionsPublicKey:
    key_id: str
    key: bytes


def seal_secret(public_key: bytes, value: SecretStr) -> str:
    """Encrypt ``value`` for GitHub with a libsodium sealed box; returns base64 text."""
    try:
        box = SealedBox(PublicKey(public_key))
        sealed = box.encrypt(value.get_secret_value().encode("utf-8"))
    except CryptoError, ValueError, TypeError:
        raise ProviderUnavailableError("Could not encrypt the Actions secret.") from None
    return base64.b64encode(sealed).decode("ascii")


class GitHubCiClient(GitHubPullClient):
    """Actions secret calls on top of the branch/file client."""

    def get_actions_public_key(self, token: SecretStr, owner: str, name: str) -> ActionsPublicKey:
        path = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}/actions/secrets/public-key"
        with self._client() as client:
            response = self._request(client, "GET", path, token)
        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError:
            raise ProviderUnavailableError(
                "GitHub API returned an invalid JSON response."
            ) from None
        if not isinstance(payload, Mapping):
            raise ProviderUnavailableError("GitHub returned an unexpected public key payload.")
        key_id, key_b64 = payload.get("key_id"), payload.get("key")
        if not isinstance(key_id, str) or not key_id or not isinstance(key_b64, str):
            raise ProviderUnavailableError("GitHub returned an unexpected public key payload.")
        try:
            key = base64.b64decode(key_b64, validate=True)
        except binascii.Error, ValueError:
            raise ProviderUnavailableError("GitHub returned an undecodable public key.") from None
        if len(key) != _PUBLIC_KEY_BYTES:
            raise ProviderUnavailableError("GitHub returned a public key of the wrong size.")
        return ActionsPublicKey(key_id=key_id, key=key)

    def put_actions_secret(
        self,
        token: SecretStr,
        owner: str,
        name: str,
        *,
        secret_name: str,
        encrypted_value: str,
        key_id: str,
    ) -> None:
        """Create or overwrite a repository Actions secret (201 created, 204 updated)."""
        path = (
            f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}/actions/secrets/"
            f"{quote(secret_name, safe='')}"
        )
        with self._client() as client:
            response = self._request(
                client,
                "PUT",
                path,
                token,
                json={"encrypted_value": encrypted_value, "key_id": key_id},
            )
        self._raise_for_status(response)
