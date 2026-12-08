"""Data access for users, memberships and server-side sessions.

Repositories only read and write rows on the session they are given; they never commit.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from aiscp.identity.models import Membership, User, UserSession


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_email(self, email: str, *, for_update: bool = False) -> User | None:
        """Case-insensitive lookup (matches the ``uq_users_lower_email`` index).

        With ``for_update`` the row is locked (``SELECT ... FOR UPDATE``) and the ORM state is
        refreshed from the database, so concurrent login attempts count failures correctly.
        """
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self._session.scalars(stmt).one_or_none()

    def count(self) -> int:
        return self._session.execute(select(func.count()).select_from(User)).scalar_one()

    def add(self, user: User) -> None:
        self._session.add(user)
        self._session.flush()


class MembershipRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, membership: Membership) -> None:
        self._session.add(membership)
        self._session.flush()

    def organization_for_user(self, user_id: uuid.UUID) -> uuid.UUID | None:
        """The user's organization (the MVP has one membership per user)."""
        stmt = (
            select(Membership.organization_id)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at)
            .limit(1)
        )
        return self._session.execute(stmt).scalar_one_or_none()


@dataclass(frozen=True, slots=True)
class DeletedSession:
    session_id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID


class SessionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, row: UserSession) -> None:
        self._session.add(row)
        self._session.flush()

    def get_by_hash(self, token_hash: bytes) -> tuple[UserSession, str] | None:
        """The session row with this token hash and its user's email, or None."""
        stmt = (
            select(UserSession, User.email)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.token_hash == token_hash)
            .execution_options(populate_existing=True)
        )
        row = self._session.execute(stmt).one_or_none()
        if row is None:
            return None
        return row[0], row[1]

    def touch(self, row: UserSession, *, seen_at: datetime, idle_expires_at: datetime) -> None:
        row.last_seen_at = seen_at
        row.idle_expires_at = idle_expires_at
        self._session.flush()

    def delete(self, row: UserSession) -> None:
        self._session.delete(row)
        self._session.flush()

    def delete_by_hash(self, token_hash: bytes) -> DeletedSession | None:
        """Delete the session with this token hash; return what was deleted, or None."""
        stmt = (
            delete(UserSession)
            .where(UserSession.token_hash == token_hash)
            .returning(UserSession.id, UserSession.organization_id, UserSession.user_id)
        )
        result = self._session.execute(stmt).one_or_none()
        if result is None:
            return None
        return DeletedSession(session_id=result[0], organization_id=result[1], user_id=result[2])
