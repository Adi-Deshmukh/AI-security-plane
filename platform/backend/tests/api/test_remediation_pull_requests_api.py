"""API tests for remediation PR publish / merge / refresh against a stateful fake GitHub.

Quick 261209-u41. The fake GitHub models branches, commits (path -> bytes trees), guarded file
writes, PRs, squash merges, update-branch and branch deletion, so the tests prove the fix lands
at the scanned location on a fresh branch, merges without conflicts and the branch is removed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import unquote

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.findings.models import Finding, FindingHistory
from aiscp.identity.models import Organization, User
from aiscp.providers.github.pulls import GitHubPullClient
from aiscp.remediation.codes import CHECKS_SCHEMA_VERSION, VALIDATION_NOTICE
from aiscp.remediation.diff import build_unified_diff, diff_sha256
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.remediation.publish import PullRequestService, SyncCounts
from aiscp.remediation.router import get_github_pull_client
from aiscp.repositories.models import Repository
from aiscp.settings.service import CredentialService
from aiscp.worker.auto_publish import AutoOutcome, auto_accept_and_publish

OWNER, NAME, PATH = "acme", "svc", "app/main.py"
TOKEN = "ghp_pullrequesttesttoken0123456789abcd"
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
ORIGINAL = b"".join(f"line {n}\n".encode() for n in range(1, 21)).replace(
    b"line 7\n", b"result = eval(x)\n"
)
PATCHED = ORIGINAL.replace(b"result = eval(x)\n", b"result = int(x)\n")


def _blob(data: bytes) -> str:
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def _sha(seed: str) -> str:
    return hashlib.sha1(seed.encode(), usedforsecurity=False).hexdigest()


@dataclass
class FakeGitHub:
    """Minimal stateful GitHub REST model for the remediation PR endpoints."""

    commits: dict[str, dict[str, bytes]] = field(default_factory=dict)
    branches: dict[str, str] = field(default_factory=dict)
    pulls: dict[int, dict[str, Any]] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    require_up_to_date: bool = False
    _counter: int = 0

    def commit(self, tree: dict[str, bytes], branch: str) -> str:
        self._counter += 1
        sha = _sha(f"commit-{self._counter}")
        self.commits[sha] = dict(tree)
        self.branches[branch] = sha
        return sha

    def tree(self, ref: str) -> dict[str, bytes]:
        return self.commits[self.branches.get(ref, ref)]

    def _pull_json(self, number: int) -> dict[str, Any]:
        pr = self.pulls[number]
        head_sha = pr["merged_head"] if pr["merged"] else self.branches.get(pr["head"], "0" * 40)
        base_tree, head_tree = self.tree("main"), self.commits.get(head_sha, {})
        conflict = any(
            base_tree.get(p) != pr["base_tree"].get(p) and head_tree.get(p) != base_tree.get(p)
            for p in head_tree
            if head_tree.get(p) != pr["base_tree"].get(p)
        )
        behind = pr["base_sha"] != self.branches["main"] and head_sha not in pr.get("updated", ())
        state = "dirty" if conflict else ("behind" if behind else "clean")
        return {
            "number": number,
            "html_url": f"https://github.com/{OWNER}/{NAME}/pull/{number}",
            "state": pr["state"],
            "merged": pr["merged"],
            "merged_at": "2026-12-09T10:00:00Z" if pr["merged"] else None,
            "merge_commit_sha": pr.get("merge_sha"),
            "head": {"sha": head_sha, "ref": pr["head"]},
            "base": {"sha": self.branches["main"], "ref": "main"},
            "mergeable": not conflict,
            "mergeable_state": state,
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        method, path = request.method, unquote(request.url.path)
        self.calls.append((method, path))
        prefix = f"/repos/{OWNER}/{NAME}"
        assert path.startswith(prefix), path
        rest = path[len(prefix) :]
        body = json.loads(request.content) if request.content else {}

        if method == "GET" and rest.startswith("/git/ref/heads/"):
            sha = self.branches.get(rest.removeprefix("/git/ref/heads/"))
            return (
                httpx.Response(404)
                if sha is None
                else httpx.Response(200, json={"object": {"sha": sha}})
            )
        if method == "POST" and rest == "/git/refs":
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.branches:
                return httpx.Response(422, json={"message": "Reference already exists"})
            self.branches[name] = body["sha"]
            return httpx.Response(201, json={})
        if method == "DELETE" and rest.startswith("/git/refs/heads/"):
            name = rest.removeprefix("/git/refs/heads/")
            if self.branches.pop(name, None) is None:
                return httpx.Response(422)
            return httpx.Response(204)
        if rest.startswith("/contents/"):
            file_path = rest.removeprefix("/contents/")
            if method == "GET":
                data = self.tree(request.url.params["ref"]).get(file_path)
                if data is None:
                    return httpx.Response(404)
                return httpx.Response(
                    200,
                    json={
                        "type": "file",
                        "encoding": "base64",
                        "content": base64.b64encode(data).decode(),
                        "sha": _blob(data),
                    },
                )
            tree = dict(self.tree(body["branch"]))
            if _blob(tree[file_path]) != body["sha"]:
                return httpx.Response(409, json={"message": "sha mismatch"})
            tree[file_path] = base64.b64decode(body["content"])
            sha = self.commit(tree, body["branch"])
            return httpx.Response(200, json={"commit": {"sha": sha}})
        if rest == "/pulls" and method == "POST":
            if any(p["head"] == body["head"] and p["state"] == "open" for p in self.pulls.values()):
                return httpx.Response(422, json={"message": "A pull request already exists"})
            assert body["draft"] is False
            number = len(self.pulls) + 1
            self.pulls[number] = {
                "head": body["head"],
                "state": "open",
                "merged": False,
                "body": body["body"],
                "title": body["title"],
                "base_sha": self.branches["main"],
                "base_tree": dict(self.tree("main")),
            }
            return httpx.Response(201, json=self._pull_json(number))
        if rest == "/pulls" and method == "GET":
            head = request.url.params["head"].split(":", 1)[1]
            return httpx.Response(
                200, json=[self._pull_json(n) for n, p in self.pulls.items() if p["head"] == head]
            )
        if rest.startswith("/pulls/"):
            parts = rest.split("/")
            number = int(parts[2])
            pr = self.pulls[number]
            if len(parts) == 3 and method == "GET":
                return httpx.Response(200, json=self._pull_json(number))
            if len(parts) == 3 and method == "PATCH":
                pr["state"] = body["state"]
                return httpx.Response(200, json=self._pull_json(number))
            info = self._pull_json(number)
            if parts[3] == "merge":
                if body["sha"] != info["head"]["sha"]:
                    return httpx.Response(409, json={"message": "Head branch was modified"})
                if not info["mergeable"]:
                    return httpx.Response(405, json={"message": "Pull Request is not mergeable"})
                if self.require_up_to_date and info["mergeable_state"] == "behind":
                    return httpx.Response(405, json={"message": "Head branch is out of date"})
                tree = dict(self.tree("main"))
                head_tree = self.commits[info["head"]["sha"]]
                for p, data in head_tree.items():
                    if data != pr["base_tree"].get(p):
                        tree[p] = data
                pr["merged_head"] = info["head"]["sha"]
                pr["merge_sha"] = self.commit(tree, "main")
                pr["merged"], pr["state"] = True, "closed"
                return httpx.Response(200, json={"sha": pr["merge_sha"], "merged": True})
            if parts[3] == "update-branch":
                if body["expected_head_sha"] != info["head"]["sha"]:
                    return httpx.Response(422)
                tree = dict(self.tree("main"))
                for p, data in self.tree(pr["head"]).items():
                    if data != pr["base_tree"].get(p):
                        tree[p] = data
                new_head = self.commit(tree, pr["head"])
                pr["updated"] = (new_head,)
                return httpx.Response(202, json={})
        return httpx.Response(500, json={"message": f"unhandled {method} {path}"})

    def merge_on_github(self, number: int) -> None:
        """Simulate a developer pressing Merge in the GitHub UI."""
        pr = self.pulls[number]
        tree = dict(self.tree("main"))
        tree.update(self.tree(pr["head"]))
        pr["merged_head"] = self.branches[pr["head"]]
        pr["merge_sha"] = self.commit(tree, "main")
        pr["merged"], pr["state"] = True, "closed"


# -- fixtures --------------------------------------------------------------------------------


@pytest.fixture
def github() -> FakeGitHub:
    gh = FakeGitHub()
    gh.commit({PATH: ORIGINAL, "README.md": b"readme\n"}, "main")
    return gh


@pytest.fixture
def pr_client(
    app: FastAPI,
    logged_in_client: TestClient,
    github: FakeGitHub,
    db_session: Session,
    api_settings: Settings,
    admin: User,
) -> TestClient:
    app.dependency_overrides[get_github_pull_client] = lambda: GitHubPullClient(
        transport=httpx.MockTransport(github.handler)
    )
    CredentialService(db_session, api_settings).put(
        Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=admin.id),
        "github_pat",
        SecretStr(TOKEN),
    )
    db_session.commit()
    return logged_in_client


def _checks(*, failed: bool = False) -> dict[str, Any]:
    return {
        "schema_version": CHECKS_SCHEMA_VERSION,
        "static_only": True,
        "notice": VALIDATION_NOTICE,
        "threshold_severity": "high",
        "checks": [
            {"name": "patch_guards", "result": "passed"},
            {
                "name": "originating_rule",
                "result": "failed" if failed else "passed",
                "rule_id": "INJ-EVAL-PY",
                "line": 7,
            },
            {"name": "new_findings", "result": "passed", "new_findings": []},
        ],
    }


def _seed(
    db: Session,
    org_id: uuid.UUID,
    *,
    status: str = "accepted",
    failed_check: bool = False,
    can_write: bool | None = None,
    repo_num: int = 9101,
) -> Remediation:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=repo_num,
        owner=OWNER,
        name=NAME,
        full_name=f"{OWNER}/{NAME}",
        clone_url=f"https://github.com/{OWNER}/{NAME}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
        can_write=can_write,
    )
    finding = Finding(
        id=uuid.uuid7(),
        organization_id=org_id,
        repository_id=repo.id,
        fingerprint=uuid.uuid4().hex * 2,
        rule_id="INJ-EVAL-PY",
        rule_name="eval on untrusted input",
        category="injection",
        cwe="CWE-94",
        severity="high",
        scanner="aiscp-rules",
        file_path=PATH,
        line=7,
        end_line=7,
        description="eval on input",
        evidence="eval(x)",
        remediation="Do not eval.",
        commit_sha="c" * 40,
        first_seen_at=NOW,
        last_seen_at=NOW,
        status="open",
        status_changed_at=NOW,
    )
    diff = build_unified_diff(PATH, ORIGINAL.decode(), PATCHED.decode(), max_bytes=1 << 20)
    rem = Remediation(
        id=uuid.uuid7(),
        organization_id=org_id,
        repository_id=repo.id,
        finding_id=finding.id,
        attempt_number=1,
        status=status,
        commit_sha="c" * 40,
        file_path=PATH,
        blob_sha=_blob(ORIGINAL),
        max_attempts=2,
        diff=diff,
        diff_sha256=diff_sha256(diff),
        explanation="Replace eval with int. cc @octocat <script>",
        checks=_checks(failed=failed_check),
        edit_start_line=7,
        edit_end_line=7,
        finished_at=NOW,
        decided_at=NOW if status in ("accepted", "dismissed") else None,
    )
    db.add(repo)
    db.flush()
    db.add(finding)
    db.flush()
    db.add(rem)
    db.commit()
    return rem


def _url(rem: Remediation, suffix: str = "") -> str:
    return f"/api/v1/remediations/{rem.id}/pull-request{suffix}"


def _audit(db: Session, action: AuditAction) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action.value)).all())


# -- publish ---------------------------------------------------------------------------------


def test_publish_commits_fix_on_fresh_branch_and_opens_pr(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, admin: User
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    rem.decided_by = admin.id  # an operator accepted this fix
    db_session.commit()
    main_before = github.branches["main"]

    resp = pr_client.post(_url(rem))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    branch = body["branch_name"]
    assert branch.startswith("aiscp/fix-")
    assert branch.endswith("-a1")
    assert body["status"] == "open"
    assert body["pr_number"] == 1
    assert body["pr_url"] == f"https://github.com/{OWNER}/{NAME}/pull/1"
    assert body["base_sha"] == main_before
    # The fix lands on the new branch at the exact scanned location; main is untouched.
    assert github.tree(branch)[PATH] == PATCHED
    assert github.tree(branch)["README.md"] == b"readme\n"
    assert github.tree("main")[PATH] == ORIGINAL
    assert github.branches["main"] == main_before
    pr = github.pulls[1]
    assert "Not sandbox-validated" in pr["body"]
    assert "accepted by an operator" in pr["body"]
    assert "@​octo" in pr["body"]
    assert "<script>" not in pr["body"]
    assert TOKEN not in resp.text
    assert len(_audit(db_session, AuditAction.REMEDIATION_PR_OPENED)) == 1

    # Retrying is idempotent: same PR, no new branch or PR.
    again = pr_client.post(_url(rem))
    assert again.status_code == 200
    assert again.json()["pr_number"] == 1
    assert len(github.pulls) == 1
    assert pr_client.get(_url(rem)).json()["pr_number"] == 1


def test_publish_reuses_pr_left_by_interrupted_attempt(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    assert pr_client.post(_url(rem)).status_code == 201
    # Simulate the DB row being lost after GitHub succeeded (e.g. crash before commit).
    db_session.execute(
        delete(RemediationPullRequest).where(RemediationPullRequest.remediation_id == rem.id)
    )
    db_session.commit()
    resp = pr_client.post(_url(rem))
    assert resp.status_code == 201
    assert resp.json()["pr_number"] == 1
    assert len(github.pulls) == 1


@pytest.mark.parametrize(
    ("kwargs", "status_code"),
    [
        ({"status": "proposed"}, 409),
        ({"failed_check": True}, 409),
        ({"can_write": False}, 409),
    ],
)
def test_publish_refusals(
    pr_client: TestClient,
    db_session: Session,
    github: FakeGitHub,
    kwargs: dict[str, Any],
    status_code: int,
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, **kwargs)
    resp = pr_client.post(_url(rem))
    assert resp.status_code == status_code, resp.text
    assert set(github.branches) == {"main"}
    assert github.pulls == {}


def test_publish_conflict_when_scanned_lines_changed_on_main(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    github.commit({PATH: ORIGINAL.replace(b"eval(x)", b"exec(x)")}, "main")
    resp = pr_client.post(_url(rem))
    assert resp.status_code == 409
    assert resp.json()["code"] == "remediation_patch_conflict"
    assert set(github.branches) == {"main"}


def test_other_tenant_cannot_see_or_publish(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    other = uuid.uuid7()
    db_session.add(Organization(id=other, name="other-org"))
    db_session.commit()
    rem = _seed(db_session, other, repo_num=9102)
    assert pr_client.post(_url(rem)).status_code == 404
    assert pr_client.get(_url(rem)).status_code == 404
    assert github.calls == []


def test_csrf_required_for_publish(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    token = pr_client.headers.pop("X-CSRF-Token")
    try:
        assert pr_client.post(_url(rem)).status_code == 403
    finally:
        pr_client.headers["X-CSRF-Token"] = token
    assert github.calls == []


# -- merge -----------------------------------------------------------------------------------


def test_merge_squashes_into_main_and_deletes_branch(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    branch = pr_client.post(_url(rem)).json()["branch_name"]

    resp = pr_client.post(_url(rem, "/merge"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "merged"
    assert body["branch_deleted"] is True
    assert body["merge_commit_sha"] == github.branches["main"]
    finding = db_session.get(Finding, rem.finding_id)
    assert finding is not None
    db_session.refresh(finding)
    assert finding.status == "fixed"
    history = db_session.scalars(
        select(FindingHistory).where(FindingHistory.finding_id == finding.id)
    ).all()
    assert any(h.reason == "Fixed by merged pull request #1" for h in history)
    assert github.tree("main")[PATH] == PATCHED
    assert branch not in github.branches
    assert not any(m == "PUT" and "force" in p for m, p in github.calls)
    assert len(_audit(db_session, AuditAction.REMEDIATION_PR_MERGED)) == 1

    # Merge is idempotent.
    assert pr_client.post(_url(rem, "/merge")).json()["status"] == "merged"
    assert len(_audit(db_session, AuditAction.REMEDIATION_PR_MERGED)) == 1


def test_merge_when_main_moved_elsewhere_has_no_conflict(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    github.commit({**github.tree("main"), "README.md": b"changed\n"}, "main")

    resp = pr_client.post(_url(rem, "/merge"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "merged"
    assert github.tree("main") == {PATH: PATCHED, "README.md": b"changed\n"}


def test_merge_updates_behind_branch_when_required_then_merges(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    github.require_up_to_date = True
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    branch = pr_client.post(_url(rem)).json()["branch_name"]
    github.commit({**github.tree("main"), "README.md": b"changed\n"}, "main")

    first = pr_client.post(_url(rem, "/merge"))
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "open"
    assert "updated with the latest default branch" in first.json()["notice"]
    assert github.tree(branch)["README.md"] == b"changed\n"

    second = pr_client.post(_url(rem, "/merge"))
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "merged"
    assert github.tree("main") == {PATH: PATCHED, "README.md": b"changed\n"}
    assert branch not in github.branches


def test_merge_rebuilds_pr_on_latest_base_when_file_moved(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    old_branch = pr_client.post(_url(rem)).json()["branch_name"]
    # Someone added lines at the top of the same file: GitHub reports the PR as conflicting.
    moved = b"# header\n" + ORIGINAL
    github.commit({**github.tree("main"), PATH: moved}, "main")

    resp = pr_client.post(_url(rem, "/merge"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "open"
    assert body["revision"] == 2
    assert body["pr_number"] == 2
    assert "rebuilt on the latest code as #2" in body["notice"]
    assert github.pulls[1]["state"] == "closed"
    assert old_branch not in github.branches
    assert github.tree(body["branch_name"])[PATH] == b"# header\n" + PATCHED

    merged = pr_client.post(_url(rem, "/merge"))
    assert merged.status_code == 200, merged.text
    assert merged.json()["status"] == "merged"
    assert github.tree("main")[PATH] == b"# header\n" + PATCHED
    assert body["branch_name"] not in github.branches
    assert len(_audit(db_session, AuditAction.REMEDIATION_PR_REBUILT)) == 1


def test_merge_refuses_when_pr_head_was_changed_by_someone_else(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    branch = pr_client.post(_url(rem)).json()["branch_name"]
    github.commit({**github.tree(branch), "evil.py": b"import os\n"}, branch)

    resp = pr_client.post(_url(rem, "/merge"))
    assert resp.status_code == 409
    assert resp.json()["code"] == "remediation_pr_head_changed"
    assert github.tree("main")[PATH] == ORIGINAL
    assert "evil.py" not in github.tree("main")


def test_merge_without_pr_is_404(pr_client: TestClient, db_session: Session) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    assert pr_client.post(_url(rem, "/merge")).status_code == 404


# -- refresh ---------------------------------------------------------------------------------


def test_refresh_after_merge_on_github_deletes_branch(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    branch = pr_client.post(_url(rem)).json()["branch_name"]
    github.merge_on_github(1)

    resp = pr_client.post(_url(rem, "/refresh"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "merged"
    assert resp.json()["branch_deleted"] is True
    assert branch not in github.branches
    finding = db_session.get(Finding, rem.finding_id)
    assert finding is not None
    db_session.refresh(finding)
    assert finding.status == "fixed"


def test_refresh_records_close_on_github(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    github.pulls[1]["state"] = "closed"
    resp = pr_client.post(_url(rem, "/refresh"))
    assert resp.json()["status"] == "closed"
    # A closed PR can be published again as a new revision.
    again = pr_client.post(_url(rem))
    assert again.status_code == 201, again.text
    assert again.json()["revision"] == 2


# -- post-scan bulk sync (quick 261210-3ng) ---------------------------------------------------


def _sync(
    db: Session,
    settings: Settings,
    github: FakeGitHub,
    repo_id: uuid.UUID,
    *,
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
) -> SyncCounts:
    service = PullRequestService(
        db, settings, GitHubPullClient(transport=httpx.MockTransport(handler or github.handler))
    )
    scope = Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=uuid.UUID(int=0))
    counts = service.sync_open_for_repository(scope, repo_id)
    db.commit()
    return counts


def test_bulk_sync_picks_up_merge_and_close_done_on_github(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    merged = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(merged))
    github.merge_on_github(1)

    counts = _sync(db_session, api_settings, github, merged.repository_id)

    assert (counts.merged, counts.closed, counts.still_open, counts.failed) == (1, 0, 0, 0)
    row = db_session.scalar(
        select(RemediationPullRequest).where(RemediationPullRequest.remediation_id == merged.id)
    )
    assert row is not None
    assert row.status == "merged"
    assert row.branch_deleted is True
    # The scan that ran is authoritative for the finding; the sync does not resolve it.
    finding = db_session.get(Finding, merged.finding_id)
    assert finding is not None
    db_session.refresh(finding)
    assert finding.status == "open"
    assert len(_audit(db_session, AuditAction.REMEDIATION_PR_MERGED)) == 1


def test_bulk_sync_records_close_and_leaves_open_prs(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))
    assert _sync(db_session, api_settings, github, rem.repository_id).still_open == 1

    github.pulls[1]["state"] = "closed"
    counts = _sync(db_session, api_settings, github, rem.repository_id)

    assert counts.closed == 1
    assert pr_client.get(_url(rem)).json()["status"] == "closed"
    # Nothing left to sync: closed rows are not fetched again.
    assert _sync(db_session, api_settings, github, rem.repository_id) == SyncCounts()


def test_bulk_sync_survives_github_errors(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    pr_client.post(_url(rem))

    def unavailable(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"message": "Bad gateway"})

    counts = _sync(db_session, api_settings, github, rem.repository_id, handler=unavailable)

    assert counts.failed == 1
    assert pr_client.get(_url(rem)).json()["status"] == "open"


# -- auto-accept + auto-publish (worker policy) -----------------------------------------------


class _BorrowedSession:
    """Context manager handing the savepoint-bound test session to code that opens its own."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(self, *exc: object) -> None:
        return None


def _auto(
    db: Session, settings: Settings, github: FakeGitHub, rem: Remediation, *, enabled: bool = True
) -> AutoOutcome:
    return auto_accept_and_publish(
        settings=settings.model_copy(update={"remediation_auto_publish": enabled}),
        session_factory=cast("Callable[[], Session]", lambda: _BorrowedSession(db)),
        scope=Scope(organization_id=rem.organization_id, user_id=uuid.uuid7()),
        remediation_id=rem.id,
        client_factory=lambda: GitHubPullClient(transport=httpx.MockTransport(github.handler)),
    )


def test_auto_publish_accepts_fully_passing_proposal_and_opens_pr(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    assert _auto(db_session, api_settings, github, rem) is AutoOutcome.PUBLISHED
    db_session.refresh(rem)
    assert rem.status == "accepted"
    assert rem.decided_by is None
    assert rem.decided_at is not None
    row = db_session.scalar(
        select(RemediationPullRequest).where(RemediationPullRequest.remediation_id == rem.id)
    )
    assert row is not None
    assert row.created_by is None
    assert github.tree(row.branch_name)[PATH] == PATCHED
    assert github.tree("main")[PATH] == ORIGINAL  # nothing merged without the operator
    accepted = _audit(db_session, AuditAction.REMEDIATION_ACCEPTED)
    assert accepted[-1].metadata_["auto"] is True
    assert accepted[-1].actor_user_id is None
    # The operator still merges explicitly.
    assert pr_client.post(_url(rem, "/merge")).json()["status"] == "merged"


def test_auto_publish_opens_pr_when_originating_rule_not_applicable(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    """Quick 261209-x2e: AI-detected findings have no rule to re-run, but still get a PR.

    The PR body must say plainly that the original issue was not re-verified and that the
    platform, not an operator, accepted the fix.
    """
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    checks = _checks()
    checks["checks"][1] = {
        "name": "originating_rule",
        "result": "not_applicable",
        "rule_id": None,
        "line": None,
    }
    rem.checks = checks
    db_session.commit()
    assert _auto(db_session, api_settings, github, rem) is AutoOutcome.PUBLISHED
    db_session.refresh(rem)
    assert rem.status == "accepted"
    body = github.pulls[1]["body"]
    assert "NOT VERIFIED" in body
    assert "no operator review is recorded" in body
    assert "accepted by an operator" not in body
    assert github.tree("main")[PATH] == ORIGINAL
    accepted = _audit(db_session, AuditAction.REMEDIATION_ACCEPTED)
    assert accepted[-1].metadata_["policy"] == "required_static_checks_passed"


@pytest.mark.parametrize("check_index", [0, 2])
def test_auto_publish_requires_patch_guards_and_rescan_passed(
    pr_client: TestClient,
    db_session: Session,
    github: FakeGitHub,
    api_settings: Settings,
    check_index: int,
) -> None:
    """NOT_APPLICABLE patch guards or re-scan is not proof: the fix waits for an operator."""
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    checks = _checks()
    checks["checks"][check_index]["result"] = "not_applicable"
    rem.checks = checks
    db_session.commit()
    assert _auto(db_session, api_settings, github, rem) is not AutoOutcome.PUBLISHED
    db_session.refresh(rem)
    assert rem.status == "proposed"
    assert github.pulls == {}


def test_auto_publish_respects_disabled_flag_and_failed_checks(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    assert _auto(db_session, api_settings, github, rem, enabled=False) is AutoOutcome.SKIPPED
    failed = _seed(
        db_session, DEFAULT_ORGANIZATION_ID, status="proposed", failed_check=True, repo_num=9103
    )
    # No AI configured here, so it cannot be replaced either: it is never pushed.
    assert _auto(db_session, api_settings, github, failed) is AutoOutcome.SKIPPED
    assert github.pulls == {}


def test_auto_publish_failure_keeps_fix_accepted_for_manual_retry(
    pr_client: TestClient, db_session: Session, github: FakeGitHub, api_settings: Settings
) -> None:
    rem = _seed(db_session, DEFAULT_ORGANIZATION_ID, status="proposed")
    github.commit({PATH: ORIGINAL.replace(b"eval(x)", b"exec(x)")}, "main")  # lines moved on
    assert _auto(db_session, api_settings, github, rem) is AutoOutcome.FAILED
    db_session.refresh(rem)
    assert rem.status == "accepted"
    assert github.pulls == {}


def test_two_fixes_from_one_scan_get_separate_branches_and_prs(
    pr_client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    """Regression: uuid7 ids of one scan share their timestamp prefix (dev-DB bug)."""
    first = _seed(db_session, DEFAULT_ORGANIZATION_ID)
    second = _seed(db_session, DEFAULT_ORGANIZATION_ID, repo_num=9104)
    a = pr_client.post(_url(first)).json()
    b = pr_client.post(_url(second)).json()
    assert a["branch_name"] != b["branch_name"]
    assert a["pr_number"] != b["pr_number"]
    assert len(github.pulls) == 2
