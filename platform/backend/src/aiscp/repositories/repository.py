"""SQLAlchemy data-access layer for repositories. Every query is organization-scoped."""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from aiscp.repositories.models import Repository


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class RepositoryRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_for_org(
        self, organization_id: uuid.UUID, *, query: str | None = None
    ) -> list[Repository]:
        stmt = select(Repository).where(Repository.organization_id == organization_id)
        if query is not None and query.strip():
            needle = f"%{_escape_like(query.strip())}%"
            stmt = stmt.where(
                or_(
                    Repository.full_name.ilike(needle, escape="\\"),
                    Repository.owner.ilike(needle, escape="\\"),
                    Repository.name.ilike(needle, escape="\\"),
                    Repository.default_branch.ilike(needle, escape="\\"),
                )
            )
        stmt = stmt.order_by(Repository.created_at.desc(), Repository.id.desc())
        return list(self._session.scalars(stmt))

    def get(
        self,
        organization_id: uuid.UUID,
        repository_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Repository | None:
        stmt = select(Repository).where(
            Repository.organization_id == organization_id,
            Repository.id == repository_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self._session.scalar(stmt)

    def get_by_provider_id(
        self, organization_id: uuid.UUID, provider: str, provider_repo_id: int
    ) -> Repository | None:
        stmt = select(Repository).where(
            Repository.organization_id == organization_id,
            Repository.provider == provider,
            Repository.provider_repo_id == provider_repo_id,
        )
        return self._session.scalar(stmt)

    def existing_provider_ids(self, organization_id: uuid.UUID, provider: str) -> set[int]:
        stmt = select(Repository.provider_repo_id).where(
            Repository.organization_id == organization_id,
            Repository.provider == provider,
        )
        return set(self._session.scalars(stmt))

    def add(self, row: Repository) -> None:
        self._session.add(row)
        self._session.flush()

    def delete(self, row: Repository) -> None:
        self._session.delete(row)
        self._session.flush()
