"""Unit tests for repository request/response schemas."""

import pytest
from pydantic import ValidationError

from aiscp.repositories.schemas import RepositoryCreate


def test_repository_create_requires_identifier() -> None:
    with pytest.raises(ValidationError):
        RepositoryCreate()


def test_repository_create_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        RepositoryCreate.model_validate({"provider_repo_id": 123, "extra_field": "nope"})


def test_repository_create_rejects_arbitrary_clone_url() -> None:
    with pytest.raises(ValidationError):
        RepositoryCreate.model_validate({"clone_url": "https://evil.example/a/b.git"})
    with pytest.raises(ValidationError):
        RepositoryCreate.model_validate({"clone_url": "file:///etc/passwd"})
    with pytest.raises(ValidationError):
        RepositoryCreate.model_validate({"clone_url": "https://user:secret@github.com/a/b.git"})


def test_repository_create_rejects_mismatching_full_name_and_clone_url() -> None:
    with pytest.raises(ValidationError):
        RepositoryCreate.model_validate(
            {
                "full_name": "acme/one",
                "clone_url": "https://github.com/acme/two.git",
            }
        )


def test_repository_create_canonicalizes_clone_url() -> None:
    payload = RepositoryCreate.model_validate({"clone_url": "https://github.com/acme/api"})
    assert payload.clone_url == "https://github.com/acme/api.git"
