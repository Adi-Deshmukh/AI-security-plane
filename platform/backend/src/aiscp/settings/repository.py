"""Data access for settings rows.

Every query filters by ``organization_id`` (tenant isolation, D-08). Repositories only read and
write rows on the session they are given; they flush but never commit.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.settings.models import AIProviderConfig, Credential, ScanningPreferences


class CredentialRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(
        self, organization_id: uuid.UUID, kind: str, *, for_update: bool = False
    ) -> Credential | None:
        stmt = select(Credential).where(
            Credential.organization_id == organization_id, Credential.kind == kind
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self._session.scalars(stmt).one_or_none()

    def add(self, credential: Credential) -> None:
        self._session.add(credential)
        self._session.flush()

    def delete(self, credential: Credential) -> None:
        self._session.delete(credential)
        self._session.flush()


class AIProviderConfigRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(
        self, organization_id: uuid.UUID, *, for_update: bool = False
    ) -> AIProviderConfig | None:
        stmt = select(AIProviderConfig).where(AIProviderConfig.organization_id == organization_id)
        if for_update:
            stmt = stmt.with_for_update()
        return self._session.scalars(stmt).one_or_none()

    def add(self, config: AIProviderConfig) -> None:
        self._session.add(config)
        self._session.flush()


class ScanningPreferencesRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(
        self, organization_id: uuid.UUID, *, for_update: bool = False
    ) -> ScanningPreferences | None:
        stmt = select(ScanningPreferences).where(
            ScanningPreferences.organization_id == organization_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self._session.scalars(stmt).one_or_none()

    def add(self, preferences: ScanningPreferences) -> None:
        self._session.add(preferences)
        self._session.flush()
