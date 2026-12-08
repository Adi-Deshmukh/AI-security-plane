"""FastAPI dependencies for repository management."""

from typing import Annotated

from fastapi import Depends

from aiscp.providers.base import SourceControlProvider
from aiscp.providers.github.client import GitHubClient


def get_github_provider() -> SourceControlProvider:
    """Return the GitHub provider client (overridable in tests)."""
    return GitHubClient()


GitHubProvider = Annotated[SourceControlProvider, Depends(get_github_provider)]
