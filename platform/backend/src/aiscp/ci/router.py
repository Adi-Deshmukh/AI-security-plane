"""CI push-trigger routes (quick 261210-1uq).

* ``POST /ci/push`` is public in the session sense: it authenticates with the per-repository
  trigger token (``Authorization: Bearer``), needs no cookie and therefore no CSRF token. The
  token dependency runs before body validation, so an unauthenticated caller learns nothing
  about the body schema. The token is never echoed or logged.
* ``POST /repositories/{id}/ci/install`` is a normal session + CSRF mutation.
"""

import uuid
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr

from aiscp.ci.github_ci import GitHubCiClient
from aiscp.ci.schemas import CiInstallOut, CiPushIn, CiPushOut
from aiscp.ci.service import CiInstallService
from aiscp.core.db import DbSession
from aiscp.core.errors import UnauthorizedError, request_id_for
from aiscp.core.routing import protected_router, public_router
from aiscp.identity.dependencies import AppSettings, CurrentScope
from aiscp.repositories.models import Repository
from aiscp.repositories.service import repository_out

push_router = public_router(prefix="/ci", tags=["ci"])
install_router = protected_router(prefix="/repositories", tags=["repositories"])

_BEARER_PREFIX = "bearer "
_MAX_AUTH_HEADER = 300


def get_github_ci_client() -> GitHubCiClient:
    """GitHub Actions/contents client (overridable in tests)."""
    return GitHubCiClient()


CiClient = Annotated[GitHubCiClient, Depends(get_github_ci_client)]


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


def _unauthorized() -> UnauthorizedError:
    return UnauthorizedError("Invalid trigger token.", headers={"WWW-Authenticate": "Bearer"})


def push_repository(
    request: Request, db: DbSession, settings: AppSettings, client: CiClient
) -> Repository:
    """Resolve the repository from the bearer trigger token, or 401."""
    header = request.headers.get("authorization", "")
    if len(header) > _MAX_AUTH_HEADER or not header.lower().startswith(_BEARER_PREFIX):
        raise _unauthorized()
    token = SecretStr(header[len(_BEARER_PREFIX) :].strip())
    try:
        return CiInstallService(db, settings, client).authenticate_push(token)
    except UnauthorizedError:
        raise _unauthorized() from None


PushRepository = Annotated[Repository, Depends(push_repository)]


@push_router.post("/push", response_model=CiPushOut, status_code=202)
def ci_push(
    body: CiPushIn,
    repo: PushRepository,
    db: DbSession,
    settings: AppSettings,
    client: CiClient,
    request_id: RequestId,
) -> CiPushOut:
    """Queue a scan for a push to the repository's default branch (GitHub Actions trigger)."""
    result = CiInstallService(db, settings, client).handle_push(
        repo, before=body.before, after=body.after, ref=body.ref, request_id=request_id
    )
    return CiPushOut(status=result.status, scan_id=result.scan_id)


@install_router.post("/{repository_id}/ci/install", response_model=CiInstallOut)
def install_ci(
    repository_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    client: CiClient,
    scope: CurrentScope,
    request_id: RequestId,
) -> CiInstallOut:
    """Install (or reinstall, rotating the trigger token) the push-scan workflow."""
    result = CiInstallService(db, settings, client).install(
        scope, repository_id, request_id=request_id
    )
    return CiInstallOut(repository=repository_out(result.repository), workflow=result.workflow)
