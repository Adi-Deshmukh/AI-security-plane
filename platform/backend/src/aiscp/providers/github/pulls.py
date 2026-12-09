"""GitHub branch, file-commit and pull-request operations for remediation PRs (quick 261209-u41).

Only REST API calls: no clone, no checkout, no repository code executed. Writes are guarded:

* file commits pass the expected blob ``sha`` (GitHub refuses with 409 if the file moved);
* merges pass the verified head ``sha`` (GitHub refuses with 409 if the PR head moved);
* branch updates pass ``expected_head_sha`` and produce a merge commit, never a force push.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from aiscp.providers.base import ProviderError, ProviderUnavailableError
from aiscp.providers.github.client import GitHubClient

_MAX_UPSTREAM_MESSAGE: Final = 200


class ProviderConflictError(ProviderError):
    """GitHub refused a guarded write because the target changed (HTTP 409/422)."""


class MergeNotAllowedError(ProviderError):
    """GitHub refused the merge (HTTP 405): conflicts, failing checks or branch protection."""


@dataclass(frozen=True, slots=True)
class RemoteFile:
    content: bytes
    blob_sha: str


@dataclass(frozen=True, slots=True)
class PullInfo:
    number: int
    html_url: str
    state: str  # "open" | "closed"
    merged: bool
    merge_commit_sha: str | None
    head_sha: str
    head_ref: str
    base_ref: str
    base_sha: str
    mergeable: bool | None
    mergeable_state: str | None


def _q(segment: str) -> str:
    return quote(segment, safe="")


def _repo(owner: str, name: str) -> str:
    return f"/repos/{_q(owner)}/{_q(name)}"


def _upstream_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    message = payload.get("message") if isinstance(payload, Mapping) else None
    if not isinstance(message, str):
        return ""
    cleaned = "".join(ch for ch in message if ch.isprintable()).strip()
    return cleaned[:_MAX_UPSTREAM_MESSAGE]


def _json_map(response: httpx.Response) -> Mapping[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        raise ProviderUnavailableError("GitHub API returned an invalid JSON response.") from None
    if not isinstance(payload, Mapping):
        raise ProviderUnavailableError("GitHub API returned an unexpected payload.")
    return payload


def _parse_pull(payload: Mapping[str, Any]) -> PullInfo:
    head = payload.get("head")
    base = payload.get("base")
    number = payload.get("number")
    html_url = payload.get("html_url")
    if (
        not isinstance(number, int)
        or not isinstance(html_url, str)
        or not html_url.startswith("https://github.com/")
        or not isinstance(head, Mapping)
        or not isinstance(base, Mapping)
        or not isinstance(head.get("sha"), str)
    ):
        raise ProviderUnavailableError("GitHub returned an unexpected pull request payload.")
    mergeable = payload.get("mergeable")
    mergeable_state = payload.get("mergeable_state")
    merge_sha = payload.get("merge_commit_sha")
    return PullInfo(
        number=number,
        html_url=html_url,
        state="open" if payload.get("state") == "open" else "closed",
        merged=bool(payload.get("merged")) or payload.get("merged_at") is not None,
        merge_commit_sha=merge_sha if isinstance(merge_sha, str) else None,
        head_sha=str(head["sha"]),
        head_ref=str(head.get("ref", "")),
        base_ref=str(base.get("ref", "")),
        base_sha=str(base.get("sha", "")),
        mergeable=mergeable if isinstance(mergeable, bool) else None,
        mergeable_state=mergeable_state if isinstance(mergeable_state, str) else None,
    )


class GitHubPullClient(GitHubClient):
    """Remediation publishing operations on top of the base GitHub client."""

    def get_branch_sha(self, token: SecretStr, owner: str, name: str, branch: str) -> str | None:
        path = f"{_repo(owner, name)}/git/ref/heads/{quote(branch, safe='/')}"
        with self._client() as client:
            response = self._request(client, "GET", path, token)
        if response.status_code == 404:
            return None
        self._raise_for_status(response)
        obj = _json_map(response).get("object")
        sha = obj.get("sha") if isinstance(obj, Mapping) else None
        if not isinstance(sha, str):
            raise ProviderUnavailableError("GitHub returned an unexpected ref payload.")
        return sha

    def get_file(
        self, token: SecretStr, owner: str, name: str, path: str, ref: str
    ) -> RemoteFile | None:
        url = f"{_repo(owner, name)}/contents/{quote(path, safe='/')}"
        with self._client() as client:
            response = self._request(client, "GET", url, token, params={"ref": ref})
        if response.status_code == 404:
            return None
        self._raise_for_status(response)
        payload = _json_map(response)
        if payload.get("type") != "file" or payload.get("encoding") != "base64":
            raise ProviderUnavailableError("GitHub did not return the file content.")
        content, sha = payload.get("content"), payload.get("sha")
        if not isinstance(content, str) or not isinstance(sha, str):
            raise ProviderUnavailableError("GitHub returned an unexpected file payload.")
        try:
            data = base64.b64decode(content, validate=False)
        except ValueError:
            raise ProviderUnavailableError("GitHub returned undecodable file content.") from None
        return RemoteFile(content=data, blob_sha=sha)

    def create_branch(self, token: SecretStr, owner: str, name: str, branch: str, sha: str) -> bool:
        """Create ``branch`` at ``sha``; ``False`` when it already exists."""
        with self._client() as client:
            response = self._request(
                client,
                "POST",
                f"{_repo(owner, name)}/git/refs",
                token,
                json={"ref": f"refs/heads/{branch}", "sha": sha},
            )
        if response.status_code == 422:
            return False
        self._raise_for_status(response)
        return True

    def put_file(
        self,
        token: SecretStr,
        owner: str,
        name: str,
        *,
        path: str,
        branch: str,
        content: bytes,
        blob_sha: str | None,
        message: str,
    ) -> str:
        """Commit ``content`` to ``path`` on ``branch``; returns the new commit sha.

        ``blob_sha`` is the expected current blob (update); ``None`` creates a new file and
        GitHub refuses (422) if one already exists.
        """
        body: dict[str, str] = {
            "message": message,
            "content": base64.b64encode(content).decode("ascii"),
            "branch": branch,
        }
        if blob_sha is not None:
            body["sha"] = blob_sha
        with self._client() as client:
            response = self._request(
                client,
                "PUT",
                f"{_repo(owner, name)}/contents/{quote(path, safe='/')}",
                token,
                json=body,
            )
        if response.status_code in (409, 422):
            raise ProviderConflictError("The file changed on the branch; the commit was refused.")
        self._raise_for_status(response)
        commit = _json_map(response).get("commit")
        sha = commit.get("sha") if isinstance(commit, Mapping) else None
        if not isinstance(sha, str):
            raise ProviderUnavailableError("GitHub returned an unexpected commit payload.")
        return sha

    def create_pull(
        self,
        token: SecretStr,
        owner: str,
        name: str,
        *,
        title: str,
        head: str,
        base: str,
        body: str,
    ) -> PullInfo | None:
        """Open a pull request; ``None`` when GitHub reports one already exists (422)."""
        with self._client() as client:
            response = self._request(
                client,
                "POST",
                f"{_repo(owner, name)}/pulls",
                token,
                json={
                    "title": title,
                    "head": head,
                    "base": base,
                    "body": body,
                    "draft": False,
                    "maintainer_can_modify": False,
                },
            )
        if response.status_code == 422:
            return None
        self._raise_for_status(response)
        return _parse_pull(_json_map(response))

    def find_pull_for_branch(
        self, token: SecretStr, owner: str, name: str, branch: str
    ) -> PullInfo | None:
        """The newest pull request (open first) whose head is ``owner:branch``."""
        with self._client() as client:
            response = self._request(
                client,
                "GET",
                f"{_repo(owner, name)}/pulls",
                token,
                params={"head": f"{owner}:{branch}", "state": "all", "per_page": 10},
            )
        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError:
            raise ProviderUnavailableError(
                "GitHub API returned an invalid JSON response."
            ) from None
        if not isinstance(payload, list):
            raise ProviderUnavailableError("GitHub returned an unexpected pull request list.")
        pulls = [_parse_pull(item) for item in payload if isinstance(item, Mapping)]
        pulls = [p for p in pulls if p.head_ref == branch]
        if not pulls:
            return None
        return sorted(pulls, key=lambda p: (p.state != "open", -p.number))[0]

    def get_pull(self, token: SecretStr, owner: str, name: str, number: int) -> PullInfo:
        with self._client() as client:
            response = self._request(client, "GET", f"{_repo(owner, name)}/pulls/{number}", token)
        self._raise_for_status(response)
        return _parse_pull(_json_map(response))

    def update_pull_branch(
        self, token: SecretStr, owner: str, name: str, number: int, expected_head_sha: str
    ) -> None:
        """Merge the base branch into the PR branch (a merge commit, never a force push)."""
        with self._client() as client:
            response = self._request(
                client,
                "PUT",
                f"{_repo(owner, name)}/pulls/{number}/update-branch",
                token,
                json={"expected_head_sha": expected_head_sha},
            )
        if response.status_code in (409, 422):
            raise ProviderConflictError("GitHub could not update the branch with the base.")
        self._raise_for_status(response)

    def merge_pull(
        self,
        token: SecretStr,
        owner: str,
        name: str,
        number: int,
        *,
        head_sha: str,
        commit_title: str,
    ) -> str:
        """Squash-merge the PR only if its head is still ``head_sha``; returns the merge sha."""
        with self._client() as client:
            response = self._request(
                client,
                "PUT",
                f"{_repo(owner, name)}/pulls/{number}/merge",
                token,
                json={"sha": head_sha, "merge_method": "squash", "commit_title": commit_title},
            )
        if response.status_code == 405:
            raise MergeNotAllowedError(
                _upstream_message(response) or "GitHub refused to merge this pull request."
            )
        if response.status_code == 409:
            raise ProviderConflictError("The pull request head changed; the merge was refused.")
        if response.status_code == 422:
            raise MergeNotAllowedError(
                _upstream_message(response) or "GitHub could not merge this pull request."
            )
        self._raise_for_status(response)
        sha = _json_map(response).get("sha")
        if not isinstance(sha, str):
            raise ProviderUnavailableError("GitHub returned an unexpected merge payload.")
        return sha

    def delete_branch(self, token: SecretStr, owner: str, name: str, branch: str) -> bool:
        """Delete ``branch``; ``False`` when it was already gone."""
        path = f"{_repo(owner, name)}/git/refs/heads/{quote(branch, safe='/')}"
        with self._client() as client:
            response = self._request(client, "DELETE", path, token)
        if response.status_code in (404, 422):
            return False
        self._raise_for_status(response)
        return True

    def close_pull(self, token: SecretStr, owner: str, name: str, number: int) -> None:
        with self._client() as client:
            response = self._request(
                client,
                "PATCH",
                f"{_repo(owner, name)}/pulls/{number}",
                token,
                json={"state": "closed"},
            )
        self._raise_for_status(response)
