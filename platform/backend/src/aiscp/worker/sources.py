"""Clone source resolution with guarded local-fixture override for isolated testing.

The local clone-source override directory (``Settings.scan_clone_source_override_dir``) exists
strictly so E2E and integration suites can exercise the real worker git pipeline without hitting
GitHub. Production settings validation rejects any non-test database or ``env='production'``.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import SecretStr

from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.gitsource.source import CloneSource
from aiscp.providers.github.validation import parse_github_repo_full_name
from aiscp.scans.models import ScanFailureCode

_log = get_logger(__name__)


class PipelineFailure(Exception):
    """Typed scan pipeline failure mapped deterministically to a ScanFailureCode."""

    def __init__(self, code: ScanFailureCode) -> None:
        self.code: ScanFailureCode = code
        super().__init__(code.value)


@dataclass(frozen=True, slots=True)
class RepositoryRef:
    """Immutable repository snapshot passed from persistence into worker execution."""

    organization_id: uuid.UUID
    repository_id: uuid.UUID
    owner: str
    name: str
    clone_url: str
    default_branch: str
    can_read: bool
    last_scanned_sha: str | None


def clone_source_for(
    settings: Settings,
    repo: RepositoryRef,
    load_token: Callable[[], SecretStr],
) -> CloneSource:
    """Resolve the git ``CloneSource`` for ``repo``, respecting any guarded test override."""
    override_dir = settings.scan_clone_source_override_dir
    if override_dir is None:
        return CloneSource.github(repo.clone_url, load_token())

    if "/" in repo.owner or "/" in repo.name or ".." in repo.owner or ".." in repo.name:
        raise ValueError("Invalid repository owner or name for override clone source.")
    owner, name = parse_github_repo_full_name(f"{repo.owner}/{repo.name}")

    override_root = override_dir.resolve()
    candidate = override_root / f"{owner}__{name}.git"
    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(override_root) or resolved == override_root:
        raise ValueError("Override repository path escaped override root.")
    if not resolved.is_dir():
        raise PipelineFailure(ScanFailureCode.GIT_NOT_FOUND)

    _log.warning(
        "scan.clone_source.override_active",
        repository_id=str(repo.repository_id),
        full_name=f"{owner}/{name}",
    )
    return CloneSource.local_fixture(resolved)
