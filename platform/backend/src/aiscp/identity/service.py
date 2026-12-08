"""Single-user identity domain: login, lockout, server-side sessions and admin bootstrap.

HTTP-free by design (D-13..D-17). Services work only on the ``Session`` and ``Settings`` they are
given and never commit: every write is flushed on the caller's session and the caller owns the
transaction. The login route commits explicitly before raising for a failed or locked login, so
the failure counter and audit rows survive the error response; the CLI uses ``session_scope()``.
"""

import math
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import text
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.identity.models import Membership, MembershipRole, User, UserSession
from aiscp.identity.passwords import (
    WeakPasswordError,
    dummy_verify,
    hash_password,
    needs_rehash,
    validate_password_policy,
    verify_password,
)
from aiscp.identity.repository import MembershipRepository, SessionRepository, UserRepository
from aiscp.identity.tokens import derive_csrf_token, hash_token, new_session_token

__all__ = [
    "ADMIN_BOOTSTRAP_LOCK_KEY",
    "AdminBootstrapService",
    "AdminExistsError",
    "AuthService",
    "InvalidEmailError",
    "IssuedSession",
    "LoginFailed",
    "LoginLocked",
    "LoginOutcome",
    "LoginSuccess",
    "MissingMembershipError",
    "ResolvedSession",
    "WeakPasswordError",
    "utcnow",
]

# Serialises concurrent ``create-admin`` runs (transaction-scoped advisory lock). Must differ from
# every other advisory-lock key in the project (e.g. ``devtools.with_db_lock.TEST_DB_LOCK_KEY``).
ADMIN_BOOTSTRAP_LOCK_KEY: Final = 0x4149_5343_0101


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class LoginSuccess:
    user: User


@dataclass(frozen=True, slots=True)
class LoginFailed:
    reason: Literal["bad_password", "unknown_account"]


@dataclass(frozen=True, slots=True)
class LoginLocked:
    retry_after_seconds: int


type LoginOutcome = LoginSuccess | LoginFailed | LoginLocked


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """A newly created session. ``raw_token`` goes into the cookie and nowhere else."""

    raw_token: str
    csrf_token: str
    absolute_expires_at: datetime
    scope: Scope

    def __repr__(self) -> str:
        return (
            f"IssuedSession(scope={self.scope!r}, absolute_expires_at={self.absolute_expires_at!r})"
        )


@dataclass(frozen=True, slots=True)
class ResolvedSession:
    session_id: uuid.UUID
    scope: Scope
    user_email: str
    csrf_token: str

    def __repr__(self) -> str:
        return f"ResolvedSession(session_id={self.session_id!r}, scope={self.scope!r})"


class AdminExistsError(ValueError):
    def __init__(self) -> None:
        super().__init__("An admin user already exists; refusing to create another.")


class InvalidEmailError(ValueError):
    def __init__(self) -> None:
        super().__init__("Email address is not valid.")


class MissingMembershipError(RuntimeError):
    """A user without an organization membership cannot hold a session (data invariant)."""


class AuthService:
    def __init__(
        self, session: Session, settings: Settings, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._users = UserRepository(session)
        self._memberships = MembershipRepository(session)
        self._sessions = SessionRepository(session)
        self._audit = AuditService(session)

    # --- login --------------------------------------------------------------------------------

    def authenticate(self, email: str, password: str) -> LoginOutcome:
        """Check credentials and update lockout state. Never raises for credential outcomes.

        All bookkeeping (counters, lock, audit rows) is flushed on the injected session; the
        caller commits.
        """
        user = self._users.get_by_email(email, for_update=True)
        if user is None:
            dummy_verify()
            self._audit.record(
                organization_id=DEFAULT_ORGANIZATION_ID,
                action=AuditAction.LOGIN_FAILED,
                metadata={"reason": "unknown_account"},
            )
            self._session.flush()
            return LoginFailed(reason="unknown_account")

        now = self._clock()
        organization_id = self._organization_for(user.id) or DEFAULT_ORGANIZATION_ID

        if user.locked_until is not None and user.locked_until > now:
            # The password is deliberately not verified while locked.
            self._audit_user_event(user, organization_id, AuditAction.LOGIN_FAILED, "locked")
            self._session.flush()
            retry_after = math.ceil((user.locked_until - now).total_seconds())
            return LoginLocked(retry_after_seconds=max(1, retry_after))

        if verify_password(user.password_hash, password):
            if needs_rehash(user.password_hash):
                user.password_hash = hash_password(password)
            user.failed_login_count = 0
            user.first_failed_at = None
            user.locked_until = None
            user.last_login_at = now
            self._audit.record(
                organization_id=organization_id,
                action=AuditAction.LOGIN_SUCCEEDED,
                actor_user_id=user.id,
                target_type="user",
                target_id=str(user.id),
            )
            self._session.flush()
            return LoginSuccess(user=user)

        self._record_failure(user, organization_id, now)
        self._session.flush()
        return LoginFailed(reason="bad_password")

    def _record_failure(self, user: User, organization_id: uuid.UUID, now: datetime) -> None:
        window = timedelta(minutes=self._settings.lockout_window_minutes)
        if user.first_failed_at is None or now - user.first_failed_at > window:
            user.failed_login_count = 0
            user.first_failed_at = now
        user.failed_login_count += 1
        self._audit_user_event(user, organization_id, AuditAction.LOGIN_FAILED, "bad_password")

        if user.failed_login_count >= self._settings.lockout_threshold:
            duration = self._settings.lockout_duration_minutes
            user.locked_until = now + timedelta(minutes=duration)
            user.failed_login_count = 0
            user.first_failed_at = None
            self._audit.record(
                organization_id=organization_id,
                action=AuditAction.LOCKOUT,
                target_type="user",
                target_id=str(user.id),
                metadata={
                    "failed_attempts": self._settings.lockout_threshold,
                    "locked_minutes": duration,
                },
            )

    def _audit_user_event(
        self, user: User, organization_id: uuid.UUID, action: AuditAction, reason: str
    ) -> None:
        # No actor: a failed attempt is not proof that this user acted.
        self._audit.record(
            organization_id=organization_id,
            action=action,
            target_type="user",
            target_id=str(user.id),
            metadata={"reason": reason},
        )

    # --- sessions -----------------------------------------------------------------------------

    def create_session(self, user: User) -> IssuedSession:
        """Issue a fresh session token for ``user``; only its SHA-256 hash is stored."""
        organization_id = self._organization_for(user.id)
        if organization_id is None:
            raise MissingMembershipError("user has no organization membership")
        now = self._clock()
        absolute_expires_at = now + timedelta(days=self._settings.session_absolute_days)
        raw_token = new_session_token()
        self._sessions.add(
            UserSession(
                organization_id=organization_id,
                user_id=user.id,
                token_hash=hash_token(raw_token),
                last_seen_at=now,
                idle_expires_at=self._idle_expiry(now, absolute_expires_at),
                absolute_expires_at=absolute_expires_at,
            )
        )
        return IssuedSession(
            raw_token=raw_token,
            csrf_token=self._csrf_for(raw_token),
            absolute_expires_at=absolute_expires_at,
            scope=Scope(organization_id=organization_id, user_id=user.id),
        )

    def resolve_session(self, raw_token: str) -> ResolvedSession | None:
        """Return the live session for ``raw_token`` and slide its idle expiry, else None.

        Expired sessions (idle or absolute) are deleted.
        """
        if not raw_token:
            return None
        found = self._sessions.get_by_hash(hash_token(raw_token))
        if found is None:
            return None
        row, user_email = found
        now = self._clock()
        if now >= row.idle_expires_at or now >= row.absolute_expires_at:
            self._sessions.delete(row)
            return None
        self._sessions.touch(
            row, seen_at=now, idle_expires_at=self._idle_expiry(now, row.absolute_expires_at)
        )
        return ResolvedSession(
            session_id=row.id,
            scope=Scope(organization_id=row.organization_id, user_id=row.user_id),
            user_email=user_email,
            csrf_token=self._csrf_for(raw_token),
        )

    def logout(self, raw_token: str) -> None:
        """Delete the session for ``raw_token``. Idempotent; audits only when a row was deleted."""
        if not raw_token:
            return
        deleted = self._sessions.delete_by_hash(hash_token(raw_token))
        if deleted is None:
            return
        self._audit.record(
            organization_id=deleted.organization_id,
            action=AuditAction.LOGOUT,
            actor_user_id=deleted.user_id,
            target_type="session",
            target_id=str(deleted.session_id),
        )
        self._session.flush()

    # --- helpers ------------------------------------------------------------------------------

    def _idle_expiry(self, now: datetime, absolute_expires_at: datetime) -> datetime:
        return min(
            now + timedelta(minutes=self._settings.session_idle_minutes), absolute_expires_at
        )

    def _csrf_for(self, raw_token: str) -> str:
        return derive_csrf_token(self._settings.session_secret.get_secret_value(), raw_token)

    def _organization_for(self, user_id: uuid.UUID) -> uuid.UUID | None:
        return self._memberships.organization_for_user(user_id)


class AdminBootstrapService:
    """Creates the single admin user (``aiscp create-admin``)."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._memberships = MembershipRepository(session)

    def create_admin(self, email: str, password: str) -> User:
        """Create the admin and its owner membership in the default organization.

        Raises:
            InvalidEmailError: the email address is not valid.
            WeakPasswordError: the password does not meet the policy.
            AdminExistsError: any user already exists.
        """
        normalized = normalize_email(email)
        validate_password_policy(password, normalized)

        self._session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": ADMIN_BOOTSTRAP_LOCK_KEY}
        )
        if self._users.count() > 0:
            raise AdminExistsError

        user = User(email=normalized, password_hash=hash_password(password))
        self._users.add(user)
        self._memberships.add(
            Membership(
                organization_id=DEFAULT_ORGANIZATION_ID,
                user_id=user.id,
                role=MembershipRole.OWNER.value,
            )
        )
        return user


def normalize_email(email: str) -> str:
    """Strip, validate (syntax only, no DNS) and lower-case an email address."""
    try:
        validated = validate_email(email.strip(), check_deliverability=False)
    except EmailNotValidError:
        raise InvalidEmailError from None
    return validated.normalized.lower()
