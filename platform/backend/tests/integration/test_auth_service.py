"""AuthService on real PostgreSQL: login outcomes, lockout, sessions, logout and audit."""

import base64
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from argon2 import PasswordHasher
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core import db as core_db
from aiscp.core.config import Settings
from aiscp.core.scope import Scope
from aiscp.identity import passwords
from aiscp.identity import service as auth_service_module
from aiscp.identity.models import User, UserSession
from aiscp.identity.service import (
    AdminBootstrapService,
    AuthService,
    LoginFailed,
    LoginLocked,
    LoginSuccess,
)
from aiscp.identity.tokens import derive_csrf_token, hash_token

EMAIL = "owner@aiscp.example"
PASSWORD = "a-long-and-unusual-passphrase"
T0 = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def _key() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://u:pw@127.0.0.1:5432/unused",  # type: ignore[arg-type]
        encryption_keys=f"k1:{_key()}",  # type: ignore[arg-type]
        active_key_id="k1",
        session_secret=_key(),  # type: ignore[arg-type]
        session_idle_minutes=720,
        session_absolute_days=7,
        lockout_threshold=5,
        lockout_window_minutes=15,
        lockout_duration_minutes=15,
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def admin(db_session: Session) -> User:
    return AdminBootstrapService(db_session).create_admin(EMAIL, PASSWORD)


@pytest.fixture
def auth(db_session: Session, settings: Settings, clock: FakeClock) -> AuthService:
    return AuthService(db_session, settings, clock=clock)


def _audit_rows(db: Session, action: AuditAction) -> list[AuditEvent]:
    return list(
        db.scalars(
            select(AuditEvent).where(AuditEvent.action == action.value).order_by(AuditEvent.id)
        )
    )


def _fresh_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.scalars(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    ).one()
    return user


@pytest.fixture
def no_second_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("authenticate must not open a second session or engine")

    monkeypatch.setattr(core_db, "session_scope", forbidden)
    monkeypatch.setattr(core_db, "get_engine", forbidden)
    monkeypatch.setattr(core_db, "create_engine", forbidden)


# --- authenticate ---------------------------------------------------------------------------


def test_correct_password_succeeds_and_resets_counters(
    auth: AuthService, admin: User, db_session: Session, clock: FakeClock
) -> None:
    assert isinstance(auth.authenticate(EMAIL, "wrong-password-123"), LoginFailed)
    outcome = auth.authenticate(EMAIL, PASSWORD)

    assert isinstance(outcome, LoginSuccess)
    assert outcome.user.id == admin.id
    user = _fresh_user(db_session, admin.id)
    assert user.failed_login_count == 0
    assert user.first_failed_at is None
    assert user.last_login_at == clock.now
    events = _audit_rows(db_session, AuditAction.LOGIN_SUCCEEDED)
    assert len(events) == 1
    assert events[0].actor_user_id == admin.id
    assert events[0].target_id == str(admin.id)


def test_email_lookup_is_case_insensitive(auth: AuthService, admin: User) -> None:
    assert isinstance(auth.authenticate("  OWNER@AISCP.Example ", PASSWORD), LoginSuccess)


def test_wrong_password_returns_failed_and_audits(
    auth: AuthService, admin: User, db_session: Session
) -> None:
    outcome = auth.authenticate(EMAIL, "wrong-password-123")

    assert outcome == LoginFailed(reason="bad_password")
    events = _audit_rows(db_session, AuditAction.LOGIN_FAILED)
    assert len(events) == 1
    assert events[0].metadata_ == {"reason": "bad_password"}
    assert events[0].target_id == str(admin.id)
    assert "wrong-password-123" not in str(events[0].metadata_)


def test_unknown_email_runs_dummy_verify_and_audits_without_email(
    auth: AuthService, admin: User, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[None] = []
    real_dummy = passwords.dummy_verify

    def spy() -> None:
        calls.append(None)
        real_dummy()

    monkeypatch.setattr(auth_service_module, "dummy_verify", spy)
    outcome = auth.authenticate("nobody@aiscp.example", PASSWORD)

    assert outcome == LoginFailed(reason="unknown_account")
    assert len(calls) == 1
    events = _audit_rows(db_session, AuditAction.LOGIN_FAILED)
    assert len(events) == 1
    assert events[0].metadata_ == {"reason": "unknown_account"}
    assert events[0].target_id is None
    assert events[0].actor_user_id is None
    assert "nobody" not in str(events[0].metadata_)


def test_failure_bookkeeping_is_flushed_on_the_callers_session(
    auth: AuthService, admin: User, db_session: Session, no_second_session: None
) -> None:
    outcome = auth.authenticate(EMAIL, "wrong-password-123")

    assert isinstance(outcome, LoginFailed)
    # A plain SELECT (no ORM identity map) sees the flushed state on the same session.
    count = db_session.execute(
        select(User.failed_login_count).where(User.id == admin.id)
    ).scalar_one()
    assert count == 1
    audit_count = db_session.execute(
        select(func.count())
        .select_from(AuditEvent)
        .where(AuditEvent.action == AuditAction.LOGIN_FAILED.value)
    ).scalar_one()
    assert audit_count == 1


def test_fifth_failure_locks_and_sixth_attempt_is_locked_without_verifying(
    auth: AuthService,
    admin: User,
    db_session: Session,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in range(5):
        assert isinstance(auth.authenticate(EMAIL, "wrong-password-123"), LoginFailed)
        clock.advance(seconds=30)

    user = _fresh_user(db_session, admin.id)
    assert user.locked_until is not None
    assert user.locked_until == T0 + timedelta(seconds=4 * 30, minutes=15)
    assert len(_audit_rows(db_session, AuditAction.LOCKOUT)) == 1

    verify_calls: list[str] = []

    def verify_spy(_hash: str, password: str) -> bool:
        verify_calls.append(password)
        return True

    monkeypatch.setattr(auth_service_module, "verify_password", verify_spy)
    outcome = auth.authenticate(EMAIL, PASSWORD)

    assert isinstance(outcome, LoginLocked)
    assert 0 < outcome.retry_after_seconds <= 900
    assert verify_calls == []
    # Locked attempts do not re-trigger the lockout.
    assert len(_audit_rows(db_session, AuditAction.LOCKOUT)) == 1


def test_failures_outside_the_window_restart_the_counter(
    auth: AuthService, admin: User, db_session: Session, clock: FakeClock
) -> None:
    for _ in range(4):
        auth.authenticate(EMAIL, "wrong-password-123")
    clock.advance(minutes=16)
    auth.authenticate(EMAIL, "wrong-password-123")

    user = _fresh_user(db_session, admin.id)
    assert user.failed_login_count == 1
    assert user.locked_until is None
    assert _audit_rows(db_session, AuditAction.LOCKOUT) == []


def test_login_succeeds_after_lock_expires(
    auth: AuthService, admin: User, db_session: Session, clock: FakeClock
) -> None:
    for _ in range(5):
        auth.authenticate(EMAIL, "wrong-password-123")
    assert isinstance(auth.authenticate(EMAIL, PASSWORD), LoginLocked)

    clock.advance(minutes=15, seconds=1)
    outcome = auth.authenticate(EMAIL, PASSWORD)

    assert isinstance(outcome, LoginSuccess)
    user = _fresh_user(db_session, admin.id)
    assert user.locked_until is None
    assert user.failed_login_count == 0


def test_successful_login_rehashes_outdated_hash(
    auth: AuthService, admin: User, db_session: Session
) -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    admin.password_hash = weak
    db_session.flush()

    assert isinstance(auth.authenticate(EMAIL, PASSWORD), LoginSuccess)
    user = _fresh_user(db_session, admin.id)
    assert user.password_hash != weak
    assert user.password_hash.startswith("$argon2id$")
    assert "t=1," not in user.password_hash


# --- sessions -------------------------------------------------------------------------------


def test_create_session_stores_only_the_token_hash(
    auth: AuthService, admin: User, db_session: Session, settings: Settings, clock: FakeClock
) -> None:
    issued = auth.create_session(admin)

    row = db_session.scalars(select(UserSession).where(UserSession.user_id == admin.id)).one()
    assert row.token_hash == hash_token(issued.raw_token)
    assert issued.raw_token.encode() not in row.token_hash
    for column in UserSession.__table__.columns:
        value = getattr(row, column.key)
        assert issued.raw_token not in str(value)
    assert row.absolute_expires_at == clock.now + timedelta(days=7)
    assert row.idle_expires_at == clock.now + timedelta(hours=12)
    assert issued.absolute_expires_at == row.absolute_expires_at
    assert issued.scope == Scope(organization_id=row.organization_id, user_id=admin.id)
    assert issued.csrf_token == derive_csrf_token(
        settings.session_secret.get_secret_value(), issued.raw_token
    )


def test_resolve_session_returns_scope_and_csrf(
    auth: AuthService, admin: User, default_org_id: uuid.UUID
) -> None:
    issued = auth.create_session(admin)
    resolved = auth.resolve_session(issued.raw_token)

    assert resolved is not None
    assert resolved.scope == Scope(organization_id=default_org_id, user_id=admin.id)
    assert resolved.user_email == EMAIL
    assert resolved.csrf_token == issued.csrf_token


def test_resolve_unknown_token_returns_none(auth: AuthService, admin: User) -> None:
    auth.create_session(admin)
    assert auth.resolve_session("not-a-real-token") is None
    assert auth.resolve_session("") is None


def test_idle_expiry_deletes_the_session(
    auth: AuthService, admin: User, db_session: Session, clock: FakeClock
) -> None:
    issued = auth.create_session(admin)
    clock.advance(hours=12, seconds=1)

    assert auth.resolve_session(issued.raw_token) is None
    remaining = db_session.execute(
        select(func.count()).select_from(UserSession).where(UserSession.user_id == admin.id)
    ).scalar_one()
    assert remaining == 0


def test_activity_slides_idle_expiry_but_never_past_absolute(
    auth: AuthService, admin: User, db_session: Session, clock: FakeClock
) -> None:
    issued = auth.create_session(admin)

    # Keep the session busy: every 11 hours is inside the 12-hour idle window.
    while clock.now + timedelta(hours=11) < T0 + timedelta(days=7):
        clock.advance(hours=11)
        assert auth.resolve_session(issued.raw_token) is not None
        row = db_session.scalars(
            select(UserSession)
            .where(UserSession.token_hash == hash_token(issued.raw_token))
            .execution_options(populate_existing=True)
        ).one()
        assert row.idle_expires_at == min(clock.now + timedelta(hours=12), T0 + timedelta(days=7))
        assert row.last_seen_at == clock.now

    clock.now = T0 + timedelta(days=7, seconds=1)
    assert auth.resolve_session(issued.raw_token) is None


def test_absolute_expiry_applies_even_when_recently_active(
    auth: AuthService, admin: User, clock: FakeClock
) -> None:
    issued = auth.create_session(admin)
    # Active every 6 hours up to one minute before the absolute limit.
    while clock.now < T0 + timedelta(days=6, hours=18):
        clock.advance(hours=6)
        assert auth.resolve_session(issued.raw_token) is not None
    clock.now = T0 + timedelta(days=7, minutes=-1)
    assert auth.resolve_session(issued.raw_token) is not None

    # One minute of inactivity later the idle window is still open, but the absolute one is not.
    clock.now = T0 + timedelta(days=7, seconds=1)
    assert auth.resolve_session(issued.raw_token) is None


def test_each_session_gets_a_new_token(auth: AuthService, admin: User) -> None:
    first = auth.create_session(admin)
    second = auth.create_session(admin)
    assert first.raw_token != second.raw_token
    assert first.csrf_token != second.csrf_token


def test_logout_deletes_row_audits_and_is_idempotent(
    auth: AuthService, admin: User, db_session: Session
) -> None:
    issued = auth.create_session(admin)
    other = auth.create_session(admin)

    auth.logout(issued.raw_token)

    assert auth.resolve_session(issued.raw_token) is None
    assert auth.resolve_session(other.raw_token) is not None
    events = _audit_rows(db_session, AuditAction.LOGOUT)
    assert len(events) == 1
    assert events[0].actor_user_id == admin.id

    auth.logout(issued.raw_token)
    auth.logout("never-issued")
    assert len(_audit_rows(db_session, AuditAction.LOGOUT)) == 1
