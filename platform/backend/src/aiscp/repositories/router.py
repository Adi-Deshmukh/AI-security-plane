"""``/repositories`` routes: GitHub token validation, discovery, import, sync and removal."""

import uuid
from typing import Annotated

from fastapi import Depends, Query, Request, Response
from sqlalchemy.orm import Session

from aiscp.core.db import get_db
from aiscp.core.errors import request_id_for
from aiscp.core.routing import protected_router
from aiscp.identity.dependencies import AppSettings, CurrentScope
from aiscp.repositories.dependencies import GitHubProvider
from aiscp.repositories.schemas import (
    GitHubRepositoryListOut,
    GitHubTokenValidationOut,
    RepositoryCreate,
    RepositoryListOut,
    RepositoryOut,
)
from aiscp.repositories.service import RepositoryService

router = protected_router(prefix="/repositories", tags=["repositories"])

DbSession = Annotated[Session, Depends(get_db)]


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


def _service(db: DbSession, settings: AppSettings, provider: GitHubProvider) -> RepositoryService:
    return RepositoryService(db, settings, provider)


@router.post("/github/validate", response_model=GitHubTokenValidationOut)
def validate_github_token(
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    request_id: RequestId,
) -> GitHubTokenValidationOut:
    """Validate the configured GitHub PAT on the backend without exposing it."""
    return _service(db, settings, provider).validate_github_token(scope, request_id=request_id)


@router.get("/github/available", response_model=GitHubRepositoryListOut)
def list_available_github_repositories(
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> GitHubRepositoryListOut:
    """Retrieve accessible GitHub repositories for the configured token."""
    return _service(db, settings, provider).list_available_github_repositories(scope, query=q)


@router.get("", response_model=RepositoryListOut)
def list_repositories(
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> RepositoryListOut:
    """List connected repositories for the current organization."""
    return _service(db, settings, provider).list_repositories(scope, query=q)


@router.post("", response_model=RepositoryOut, status_code=201)
def add_repository(
    body: RepositoryCreate,
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    request_id: RequestId,
) -> RepositoryOut:
    """Validate access via GitHub API and register a repository on the platform."""
    return _service(db, settings, provider).add_repository(scope, body, request_id=request_id)


@router.get("/{repository_id}", response_model=RepositoryOut)
def get_repository(
    repository_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
) -> RepositoryOut:
    """Retrieve stored metadata for one connected repository."""
    return _service(db, settings, provider).get_repository(scope, repository_id)


@router.post("/{repository_id}/sync", response_model=RepositoryOut)
def sync_repository(
    repository_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    request_id: RequestId,
) -> RepositoryOut:
    """Refresh repository metadata, default branch, permissions and last commit from GitHub."""
    return _service(db, settings, provider).sync_repository(
        scope, repository_id, request_id=request_id
    )


@router.delete(
    "/{repository_id}",
    status_code=204,
    response_class=Response,
    responses={404: {"description": "Repository not found"}},
)
def delete_repository(
    repository_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    provider: GitHubProvider,
    scope: CurrentScope,
    request_id: RequestId,
) -> Response:
    """Remove a connected repository from the platform."""
    _service(db, settings, provider).remove_repository(scope, repository_id, request_id=request_id)
    return Response(status_code=204)
