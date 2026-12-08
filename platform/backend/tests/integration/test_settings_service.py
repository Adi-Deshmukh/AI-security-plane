"""Settings services on real PostgreSQL: write-only credentials, AI config, scanning preferences.

Covers D-19..D-25: encryption at rest, undecryptable status instead of errors, blank = unchanged,
audit of every change without secret values, and tenant isolation by organization id.
"""

import base64
import json
import os
import uuid
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings
from aiscp.core.crypto import Sealed, SecretBox, UndecryptableError, build_aad
from aiscp.core.errors import BadRequestError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.identity.models import Organization
from aiscp.identity.service import AdminBootstrapService
from aiscp.settings.models import AIProviderConfig, Credential, ScanningPreferences
from aiscp.settings.schemas import AIProviderConfigUpdate, ScanningPreferencesUpdate
from aiscp.settings.service import (
    AIProviderService,
    AIProviderUpdateResult,
    CredentialService,
    CredentialWriteError,
    ScanningPreferencesService,
    SettingsOverviewService,
)

GITHUB_CANARY = "ghp_CANARY_settings_0123456789abcdefABCDEF"
GITHUB_CANARY_2 = "ghp_CANARY_settings_second_9876543210zyx"
AI_CANARY = "sk-CANARY_settings_ai_key_5f4e3d2c1b0a"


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
    )


@pytest.fixture
def scope(db_session: Session, default_org_id: uuid.UUID) -> Scope:
    user = AdminBootstrapService(db_session).create_admin(
        "owner@aiscp.example", "a-long-and-unusual-passphrase"
    )
    return Scope(organization_id=default_org_id, user_id=user.id)


@pytest.fixture
def credentials(db_session: Session, settings: Settings) -> CredentialService:
    return CredentialService(db_session, settings)


def _audits(db: Session, action: AuditAction | None = None) -> list[AuditEvent]:
    stmt = select(AuditEvent).order_by(AuditEvent.created_at, AuditEvent.id)
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action.value)
    else:
        stmt = stmt.where(AuditEvent.action.notlike("auth.%"))
    return list(db.scalars(stmt))


def _credential_row(db: Session, org_id: uuid.UUID, kind: str) -> Credential | None:
    return db.scalars(
        select(Credential)
        .where(Credential.organization_id == org_id, Credential.kind == kind)
        .execution_options(populate_existing=True)
    ).one_or_none()


def _all_text_of(db: Session, table: str) -> str:
    rows = db.execute(text(f"SELECT row_to_json(t)::text FROM {table} t")).scalars().all()  # noqa: S608
    return "\n".join(rows)


def _other_org(db: Session) -> uuid.UUID:
    org = Organization(name="Second org")
    db.add(org)
    db.flush()
    return org.id


# --- Credentials -----------------------------------------------------------------------------


def test_metadata_when_absent(credentials: CredentialService, scope: Scope) -> None:
    meta = credentials.metadata(scope, "github_pat")
    assert meta.kind == "github_pat"
    assert meta.configured is False
    assert meta.status is None
    assert meta.updated_at is None


def test_put_encrypts_and_audits_without_value(
    db_session: Session, credentials: CredentialService, scope: Scope, settings: Settings
) -> None:
    meta = credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY), request_id="req-1")
    assert meta.configured is True
    assert meta.status == "ok"
    assert meta.updated_at is not None
    assert GITHUB_CANARY not in meta.model_dump_json()

    row = _credential_row(db_session, scope.organization_id, "github_pat")
    assert row is not None
    assert row.key_id == "k1"
    assert len(row.nonce) == 12
    assert GITHUB_CANARY.encode() not in row.ciphertext
    assert row.updated_by == scope.user_id
    # Bound to org|kind|row id.
    box = SecretBox(settings.key_ring())
    aad = build_aad(scope.organization_id, "github_pat", row.id)
    assert box.decrypt(Sealed(row.key_id, row.nonce, row.ciphertext), aad) == GITHUB_CANARY

    events = _audits(db_session)
    assert [e.action for e in events] == ["credential.set"]
    event = events[0]
    assert event.actor_user_id == scope.user_id
    assert event.target_type == "credential"
    assert event.target_id == "github_pat"
    assert event.request_id == "req-1"
    assert GITHUB_CANARY not in json.dumps(event.metadata_)

    assert GITHUB_CANARY not in _all_text_of(db_session, "credentials")
    assert GITHUB_CANARY not in _all_text_of(db_session, "audit_events")


def test_put_does_not_log_value(
    credentials: CredentialService, scope: Scope, capsys: pytest.CaptureFixture[str]
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    credentials.metadata(scope, "github_pat")
    captured = capsys.readouterr()
    assert GITHUB_CANARY not in captured.out
    assert GITHUB_CANARY not in captured.err


def test_put_again_replaces_with_fresh_nonce(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    first = _credential_row(db_session, scope.organization_id, "github_pat")
    assert first is not None
    first_id, first_nonce, first_ct = first.id, first.nonce, first.ciphertext

    meta = credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY_2))
    assert meta.status == "ok"
    second = _credential_row(db_session, scope.organization_id, "github_pat")
    assert second is not None
    assert second.id == first_id
    assert second.nonce != first_nonce
    assert second.ciphertext != first_ct
    assert credentials.reveal_for_internal_use(scope, "github_pat").get_secret_value() == (
        GITHUB_CANARY_2
    )
    assert [e.action for e in _audits(db_session)] == ["credential.set", "credential.replaced"]


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_blank_put_leaves_value_unchanged(
    db_session: Session, credentials: CredentialService, scope: Scope, blank: str
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    before = _credential_row(db_session, scope.organization_id, "github_pat")
    assert before is not None
    snapshot = (before.nonce, before.ciphertext, before.updated_at)

    meta = credentials.put(scope, "github_pat", SecretStr(blank))
    assert meta.configured is True
    assert meta.status == "ok"

    after = _credential_row(db_session, scope.organization_id, "github_pat")
    assert after is not None
    assert (after.nonce, after.ciphertext, after.updated_at) == snapshot
    assert [e.action for e in _audits(db_session)] == ["credential.set"]


def test_blank_put_when_absent_creates_nothing(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    meta = credentials.put(scope, "ai_api_key", SecretStr("  "))
    assert meta.configured is False
    assert _credential_row(db_session, scope.organization_id, "ai_api_key") is None
    assert _audits(db_session) == []


def test_unknown_kind_rejected(credentials: CredentialService, scope: Scope) -> None:
    with pytest.raises(BadRequestError):
        credentials.put(scope, "aws_key", SecretStr(GITHUB_CANARY))  # type: ignore[arg-type]


def test_remove_deletes_and_audits_then_not_found(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    credentials.remove(scope, "github_pat")
    assert _credential_row(db_session, scope.organization_id, "github_pat") is None
    assert [e.action for e in _audits(db_session)] == ["credential.set", "credential.removed"]
    assert credentials.metadata(scope, "github_pat").configured is False

    with pytest.raises(NotFoundError):
        credentials.remove(scope, "github_pat")
    assert len(_audits(db_session, AuditAction.CREDENTIAL_REMOVED)) == 1


def test_unknown_key_id_reports_undecryptable(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    db_session.execute(
        text("UPDATE credentials SET key_id = 'k9' WHERE organization_id = :org"),
        {"org": scope.organization_id},
    )
    db_session.expire_all()
    meta = credentials.metadata(scope, "github_pat")
    assert meta.configured is True
    assert meta.status == "undecryptable"
    with pytest.raises(UndecryptableError):
        credentials.reveal_for_internal_use(scope, "github_pat")


def test_tampered_ciphertext_reports_undecryptable(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    db_session.execute(
        text(
            "UPDATE credentials "
            "SET ciphertext = set_byte(ciphertext, 0, get_byte(ciphertext, 0) # 1) "
            "WHERE organization_id = :org"
        ),
        {"org": scope.organization_id},
    )
    db_session.expire_all()
    assert credentials.metadata(scope, "github_pat").status == "undecryptable"


def test_ciphertext_copied_to_another_kind_is_undecryptable(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    db_session.execute(
        text(
            "INSERT INTO credentials (id, organization_id, kind, key_id, nonce, ciphertext) "
            "SELECT :new_id, organization_id, 'ai_api_key', key_id, nonce, ciphertext "
            "FROM credentials WHERE organization_id = :org AND kind = 'github_pat'"
        ),
        {"new_id": uuid.uuid7(), "org": scope.organization_id},
    )
    db_session.expire_all()
    meta = credentials.metadata(scope, "ai_api_key")
    assert meta.configured is True
    assert meta.status == "undecryptable"
    assert credentials.metadata(scope, "github_pat").status == "ok"


def test_replacing_undecryptable_credential_recovers(
    db_session: Session, credentials: CredentialService, scope: Scope
) -> None:
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    db_session.execute(
        text("UPDATE credentials SET key_id = 'k9' WHERE organization_id = :org"),
        {"org": scope.organization_id},
    )
    db_session.expire_all()
    assert credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY_2)).status == "ok"


def test_rotation_new_writes_use_active_key(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    CredentialService(db_session, settings).put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    old_key = base64.b64encode(settings.key_ring().keys["k1"]).decode("ascii")
    rotated = Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://u:pw@127.0.0.1:5432/unused",  # type: ignore[arg-type]
        encryption_keys=f"k1:{old_key},k2:{_key()}",  # type: ignore[arg-type]
        active_key_id="k2",
        session_secret=_key(),  # type: ignore[arg-type]
    )
    service = CredentialService(db_session, rotated)
    assert service.metadata(scope, "github_pat").status == "ok"
    service.put(scope, "github_pat", SecretStr(GITHUB_CANARY_2))
    row = _credential_row(db_session, scope.organization_id, "github_pat")
    assert row is not None
    assert row.key_id == "k2"


def test_other_organization_credentials_are_invisible(
    db_session: Session, credentials: CredentialService, scope: Scope, settings: Settings
) -> None:
    other_org = _other_org(db_session)
    other_scope = Scope(organization_id=other_org, user_id=scope.user_id)
    CredentialService(db_session, settings).put(other_scope, "github_pat", SecretStr(GITHUB_CANARY))

    assert credentials.metadata(scope, "github_pat").configured is False
    with pytest.raises(NotFoundError):
        credentials.remove(scope, "github_pat")
    with pytest.raises(NotFoundError):
        credentials.reveal_for_internal_use(scope, "github_pat")
    assert _credential_row(db_session, other_org, "github_pat") is not None

    # Writing in the default org creates a separate row; the other org's row is untouched.
    credentials.put(scope, "github_pat", SecretStr(GITHUB_CANARY_2))
    assert credentials.reveal_for_internal_use(other_scope, "github_pat").get_secret_value() == (
        GITHUB_CANARY
    )


def test_reveal_returns_secretstr(credentials: CredentialService, scope: Scope) -> None:
    credentials.put(scope, "ai_api_key", SecretStr(AI_CANARY))
    revealed = credentials.reveal_for_internal_use(scope, "ai_api_key")
    assert isinstance(revealed, SecretStr)
    assert AI_CANARY not in repr(revealed)
    assert revealed.get_secret_value() == AI_CANARY


# --- Scanning preferences --------------------------------------------------------------------


def test_scanning_defaults_without_row(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    prefs = ScanningPreferencesService(db_session, settings).get(scope)
    assert prefs.min_severity == "low"
    assert prefs.enabled_categories == ["sast", "secrets", "dependencies"]
    assert prefs.excluded_globs == []
    assert prefs.max_file_size_kb == 1024
    assert prefs.customized is False
    assert prefs.updated_at is None


def test_scanning_update_persists_and_audits_changed_fields(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    service = ScanningPreferencesService(db_session, settings)
    update = ScanningPreferencesUpdate(
        min_severity="high",
        enabled_categories=["secrets", "sast", "dependencies"],
        excluded_globs=["vendor/**", "**/*.min.js"],
        max_file_size_kb=1024,
    )
    out = service.update(scope, update, request_id="req-s")
    assert out.customized is True
    assert out.min_severity == "high"
    assert out.excluded_globs == ["vendor/**", "**/*.min.js"]
    assert out.updated_at is not None

    again = service.get(scope)
    assert again.customized is True
    assert again.min_severity == "high"
    assert sorted(again.enabled_categories) == ["dependencies", "sast", "secrets"]

    events = _audits(db_session, AuditAction.SCANNING_PREFERENCES_UPDATED)
    assert len(events) == 1
    assert events[0].metadata_ == {"changed_fields": ["excluded_globs", "min_severity"]}
    assert events[0].request_id == "req-s"

    row = db_session.scalars(
        select(ScanningPreferences).where(
            ScanningPreferences.organization_id == scope.organization_id
        )
    ).one()
    assert row.updated_by == scope.user_id


def test_scanning_is_per_organization(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    other_scope = Scope(organization_id=_other_org(db_session), user_id=scope.user_id)
    service = ScanningPreferencesService(db_session, settings)
    service.update(
        other_scope,
        ScanningPreferencesUpdate(
            min_severity="critical",
            enabled_categories=["sast"],
            excluded_globs=[],
            max_file_size_kb=5,
        ),
    )
    assert service.get(scope).customized is False
    assert service.get(other_scope).min_severity == "critical"


# --- AI provider -----------------------------------------------------------------------------


def _ai_update(**overrides: Any) -> AIProviderConfigUpdate:
    data: dict[str, Any] = {"provider": "anthropic", "model": "claude-x", "base_url": None}
    data.update(overrides)
    return AIProviderConfigUpdate.model_validate(data)


def test_ai_update_with_key_saves_both_and_audits_once_each(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    result = AIProviderService(db_session, settings).update(
        scope, _ai_update(api_key=AI_CANARY), request_id="req-ai"
    )
    assert isinstance(result, AIProviderUpdateResult)
    assert result.key_status == "saved"
    assert result.config.provider == "anthropic"
    assert result.config.model == "claude-x"
    assert result.config.base_url is None
    assert result.config.updated_at is not None
    assert AI_CANARY not in repr(result)

    assert [e.action for e in _audits(db_session)] == ["ai_config.updated", "credential.set"]
    config_event = _audits(db_session, AuditAction.AI_CONFIG_UPDATED)[0]
    assert config_event.metadata_ == {
        "provider": "anthropic",
        "model": "claude-x",
        "base_url_set": False,
    }
    assert AI_CANARY not in _all_text_of(db_session, "audit_events")
    assert AI_CANARY not in _all_text_of(db_session, "ai_provider_configs")

    meta = CredentialService(db_session, settings).metadata(scope, "ai_api_key")
    assert meta.configured is True
    assert meta.status == "ok"


@pytest.mark.parametrize("api_key", [None, "", "   "])
def test_ai_update_without_key_leaves_key_untouched(
    db_session: Session, scope: Scope, settings: Settings, api_key: str | None
) -> None:
    service = AIProviderService(db_session, settings)
    service.update(scope, _ai_update(api_key=AI_CANARY))
    before = _credential_row(db_session, scope.organization_id, "ai_api_key")
    assert before is not None
    snapshot = (before.nonce, before.ciphertext)

    # Same destination (provider + base_url); only the model changes.
    result = service.update(scope, _ai_update(model="claude-y", api_key=api_key))
    assert result.key_status == "unchanged"
    after = _credential_row(db_session, scope.organization_id, "ai_api_key")
    assert after is not None
    assert (after.nonce, after.ciphertext) == snapshot
    assert [e.action for e in _audits(db_session)] == [
        "ai_config.updated",
        "credential.set",
        "ai_config.updated",
    ]


# --- BE-WR-03: the stored AI key is bound to its destination ----------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "openai"},
        {"provider": "openai_compatible", "base_url": "https://attacker.example.com/v1"},
        {"base_url": "https://proxy.example.com/v1"},
    ],
)
@pytest.mark.parametrize("api_key", [None, "", "   "])
def test_ai_destination_change_without_key_removes_stored_key(
    db_session: Session,
    scope: Scope,
    settings: Settings,
    change: dict[str, Any],
    api_key: str | None,
) -> None:
    service = AIProviderService(db_session, settings)
    service.update(scope, _ai_update(api_key=AI_CANARY))

    result = service.update(scope, _ai_update(api_key=api_key, **change))

    assert result.key_status == "removed"
    assert _credential_row(db_session, scope.organization_id, "ai_api_key") is None
    assert CredentialService(db_session, settings).metadata(scope, "ai_api_key").configured is False
    assert [e.action for e in _audits(db_session)][-2:] == [
        "ai_config.updated",
        "credential.removed",
    ]
    removed = _audits(db_session, AuditAction.CREDENTIAL_REMOVED)[-1]
    assert removed.metadata_ == {"kind": "ai_api_key", "reason": "ai_destination_changed"}
    assert removed.target_id == "ai_api_key"
    assert AI_CANARY not in _all_text_of(db_session, "audit_events")


def test_ai_destination_change_with_new_key_replaces_it(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    service = AIProviderService(db_session, settings)
    service.update(scope, _ai_update(api_key=AI_CANARY))

    result = service.update(
        scope,
        _ai_update(
            provider="openai_compatible",
            base_url="https://proxy.example.com/v1",
            api_key="sk-CANARY_settings_ai_key_second_0000",
        ),
    )

    assert result.key_status == "saved"
    assert CredentialService(db_session, settings).reveal_for_internal_use(
        scope, "ai_api_key"
    ).get_secret_value() == ("sk-CANARY_settings_ai_key_second_0000")
    assert _audits(db_session, AuditAction.CREDENTIAL_REMOVED) == []


def test_ai_first_config_without_key_removes_an_unbound_key(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    # A key stored before any provider config has never been bound to a destination.
    CredentialService(db_session, settings).put(scope, "ai_api_key", SecretStr(AI_CANARY))

    result = AIProviderService(db_session, settings).update(scope, _ai_update())

    assert result.key_status == "removed"
    assert _credential_row(db_session, scope.organization_id, "ai_api_key") is None


def test_ai_destination_change_without_stored_key_is_unchanged(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    service = AIProviderService(db_session, settings)
    service.update(scope, _ai_update())

    result = service.update(scope, _ai_update(provider="openai"))

    assert result.key_status == "unchanged"
    assert _audits(db_session, AuditAction.CREDENTIAL_REMOVED) == []


def test_ai_update_upserts_single_row(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    service = AIProviderService(db_session, settings)
    service.update(scope, _ai_update())
    result = service.update(
        scope,
        _ai_update(provider="openai_compatible", model="llama3", base_url="http://localhost:11434"),
    )
    assert result.config.provider == "openai_compatible"
    assert result.config.base_url == "http://localhost:11434"
    rows = db_session.scalars(
        select(AIProviderConfig).where(AIProviderConfig.organization_id == scope.organization_id)
    ).all()
    assert len(rows) == 1
    assert rows[0].updated_by == scope.user_id
    events = _audits(db_session, AuditAction.AI_CONFIG_UPDATED)
    assert len(events) == 2
    assert events[1].metadata_["base_url_set"] is True
    assert service.get(scope) == result.config


def test_ai_get_without_row_is_none(db_session: Session, scope: Scope, settings: Settings) -> None:
    assert AIProviderService(db_session, settings).get(scope) is None


def test_ai_update_service_rejects_compatible_without_base_url(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    data = AIProviderConfigUpdate.model_construct(
        provider="openai_compatible", model="m", base_url=None, api_key=None
    )
    with pytest.raises(BadRequestError):
        AIProviderService(db_session, settings).update(scope, data)


def test_ai_update_key_failure_keeps_config(
    db_session: Session, scope: Scope, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_put(*_args: Any, **_kwargs: Any) -> Any:
        raise CredentialWriteError

    monkeypatch.setattr(CredentialService, "put", failing_put)
    result = AIProviderService(db_session, settings).update(scope, _ai_update(api_key=AI_CANARY))
    assert result.key_status == "failed"
    assert result.config.provider == "anthropic"

    assert _credential_row(db_session, scope.organization_id, "ai_api_key") is None
    actions = [e.action for e in _audits(db_session)]
    assert actions == ["ai_config.updated"]
    config_row = db_session.scalars(
        select(AIProviderConfig).where(AIProviderConfig.organization_id == scope.organization_id)
    ).one()
    assert config_row.model == "claude-x"


def test_ai_update_key_db_failure_rolls_back_only_key(
    db_session: Session, scope: Scope, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_put = CredentialService.put

    def put_then_violate(self: CredentialService, *args: Any, **kwargs: Any) -> Any:
        meta = real_put(self, *args, **kwargs)
        # Force a constraint violation after the key row and its audit row are flushed.
        db_session.execute(
            text(
                "INSERT INTO credentials (id, organization_id, kind, key_id, nonce, ciphertext) "
                "VALUES (:id, :org, 'not_a_kind', 'k1', '\\x00', '\\x00')"
            ),
            {"id": uuid.uuid7(), "org": scope.organization_id},
        )
        return meta

    monkeypatch.setattr(CredentialService, "put", put_then_violate)
    result = AIProviderService(db_session, settings).update(scope, _ai_update(api_key=AI_CANARY))
    assert result.key_status == "failed"
    assert _credential_row(db_session, scope.organization_id, "ai_api_key") is None
    assert [e.action for e in _audits(db_session)] == ["ai_config.updated"]
    assert AIProviderService(db_session, settings).get(scope) is not None


def test_ai_update_does_not_swallow_unexpected_errors(
    db_session: Session, scope: Scope, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_put(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(CredentialService, "put", broken_put)
    with pytest.raises(RuntimeError):
        AIProviderService(db_session, settings).update(scope, _ai_update(api_key=AI_CANARY))


def test_credential_write_error_from_bad_key_ring(
    db_session: Session, scope: Scope, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_ring(self: Settings) -> Any:
        raise KeyError("k1")

    monkeypatch.setattr(Settings, "key_ring", no_ring)
    with pytest.raises(CredentialWriteError):
        CredentialService(db_session, settings).put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    assert _credential_row(db_session, scope.organization_id, "github_pat") is None


# --- Overview --------------------------------------------------------------------------------


def test_overview_combines_everything(
    db_session: Session, scope: Scope, settings: Settings
) -> None:
    CredentialService(db_session, settings).put(scope, "github_pat", SecretStr(GITHUB_CANARY))
    overview = SettingsOverviewService(db_session, settings).get(scope)
    assert overview.github.configured is True
    assert overview.github.status == "ok"
    assert overview.ai_api_key.configured is False
    assert overview.ai_provider is None
    assert overview.scanning.customized is False
    dumped = overview.model_dump_json()
    assert GITHUB_CANARY not in dumped
    assert "ciphertext" not in dumped
    assert "nonce" not in dumped
