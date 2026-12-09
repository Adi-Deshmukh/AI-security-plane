"""A stateful fake of the GitHub REST endpoints the CI push-trigger install uses (261210-1uq).

Models the Actions secrets public key (a real libsodium key pair, so tests can decrypt what the
platform uploaded), Actions secrets, and file contents on branches with GitHub's guarded write
semantics (create without ``sha`` fails if the file exists; update needs the current blob sha).
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import httpx
from nacl.public import PrivateKey, SealedBox

from aiscp.ci.github_ci import GitHubCiClient

OWNER = "acme"
NAME = "svc"
KEY_ID = "568250167242549743"


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


@dataclass
class FakeCiGitHub:
    owner: str = OWNER
    name: str = NAME
    private_key: PrivateKey = field(default_factory=PrivateKey.generate)
    files: dict[tuple[str, str], bytes] = field(default_factory=dict)
    secrets: dict[str, tuple[str, str]] = field(default_factory=dict)
    commits: list[dict[str, Any]] = field(default_factory=list)
    calls: list[tuple[str, str]] = field(default_factory=list)
    # Operation name ("public_key", "secret_put", "contents_get", "contents_put") -> status.
    fail: dict[str, int] = field(default_factory=dict)
    # Drop the next N contents PUTs at the connection level. With ``drop_lands`` the write is
    # applied first and only the response is lost (it committed on GitHub's side).
    drop_puts: int = 0
    drop_lands: bool = False

    def client(self) -> GitHubCiClient:
        return GitHubCiClient(transport=httpx.MockTransport(self.handler))

    def decrypt_secret(self, name: str) -> str:
        encrypted, _key_id = self.secrets[name]
        box = SealedBox(self.private_key)
        return box.decrypt(base64.b64decode(encrypted)).decode("utf-8")

    def _failure(self, op: str) -> httpx.Response | None:
        status = self.fail.get(op)
        if status is None:
            return None
        return httpx.Response(status, json={"message": f"injected {op} failure"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        self.calls.append((request.method, path))
        prefix = f"/repos/{self.owner}/{self.name}"
        if not path.startswith(prefix):
            return httpx.Response(404, json={"message": "Not Found"})
        rest = path[len(prefix) :]
        if rest == "/actions/secrets/public-key" and request.method == "GET":
            return self._failure("public_key") or httpx.Response(
                200,
                json={
                    "key_id": KEY_ID,
                    "key": base64.b64encode(bytes(self.private_key.public_key)).decode(),
                },
            )
        if rest.startswith("/actions/secrets/") and request.method == "PUT":
            failure = self._failure("secret_put")
            if failure is not None:
                return failure
            body = json.loads(request.content)
            if body.get("key_id") != KEY_ID:
                return httpx.Response(422, json={"message": "bad key id"})
            name = rest.rsplit("/", 1)[1]
            created = name not in self.secrets
            self.secrets[name] = (body["encrypted_value"], body["key_id"])
            return httpx.Response(201 if created else 204)
        if rest.startswith("/contents/"):
            file_path = rest[len("/contents/") :]
            if request.method == "GET":
                failure = self._failure("contents_get")
                if failure is not None:
                    return failure
                ref = request.url.params.get("ref", "")
                data = self.files.get((ref, file_path))
                if data is None:
                    return httpx.Response(404, json={"message": "Not Found"})
                return httpx.Response(
                    200,
                    json={
                        "type": "file",
                        "encoding": "base64",
                        "content": base64.b64encode(data).decode(),
                        "sha": blob_sha(data),
                    },
                )
            if request.method == "PUT":
                failure = self._failure("contents_put")
                if failure is not None:
                    return failure
                dropping = self.drop_puts > 0
                if dropping:
                    self.drop_puts -= 1
                    if not self.drop_lands:
                        raise httpx.RemoteProtocolError("Server disconnected", request=request)
                body = json.loads(request.content)
                key = (body["branch"], file_path)
                current = self.files.get(key)
                if current is None and "sha" in body:
                    return httpx.Response(422, json={"message": "sha for a missing file"})
                if current is not None and body.get("sha") != blob_sha(current):
                    return httpx.Response(409, json={"message": "sha does not match"})
                content = base64.b64decode(body["content"])
                self.files[key] = content
                commit_sha = hashlib.sha1(
                    f"c{len(self.commits)}".encode(), usedforsecurity=False
                ).hexdigest()
                self.commits.append({"message": body["message"], "path": file_path, **body})
                if dropping:  # committed, but the response never reaches the client
                    raise httpx.RemoteProtocolError("Server disconnected", request=request)
                return httpx.Response(
                    201 if current is None else 200, json={"commit": {"sha": commit_sha}}
                )
        return httpx.Response(404, json={"message": "Not Found"})
