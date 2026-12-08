"""Settings domain services (D-19..D-25).

* ``CredentialService``: write-only secrets. Values are sealed with ``SecretBox`` and bound to
  ``organization_id|kind|row_id``; callers only ever get metadata back. A secret that cannot be
  decrypted is reported as ``status="undecryptable"`` rather than raising.
* ``AIProviderService``: non-secret provider config, plus the single write path for the AI key.
* ``ScanningPreferencesService``: per-organization scanning preferences with defaults.
* ``SettingsOverviewService``: everything the dashboard needs in one call.

All methods take a ``Scope`` and touch only that organization's rows. Services flush but never
commit; the caller owns the transaction. Secret values are never logged or audited.
"""

import uuid
from dataclasses import dataclass
from typing import Final, Literal, get_args

import structlog
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import ConfigError, Settings
from aiscp.core.crypto import Sealed, SecretBox, UndecryptableError, build_aad
from aiscp.core.errors import BadRequestError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.settings.models import AIProviderConfig, Credential, ScanningPreferences
from aiscp.settings.repository import (
    AIProviderConfigRepository,
    CredentialRepository,
    ScanningPreferencesRepository,
)
from aiscp.settings.schemas import (
    DEFAULT_MAX_FILE_SIZE_KB,
    DEFAULT_MIN_SEVERITY,
    SCANNER_CATEGORIES,
    AIProviderConfigOut,
    AIProviderConfigUpdate,
    CredentialKind,
    CredentialMetadata,
    ScannerCategory,
    ScanningPreferencesOut,
    ScanningPreferencesUpdate,
    SettingsOverview,
)

_log = structlog.get_logger(__name__)

_CREDENTIAL_KINDS: Final = frozenset(get_args(CredentialKind))

KeyStatus = Literal["unchanged", "saved", "failed", "removed"]
AI_DESTINATION_CHANGED: Final = "ai_destination_changed"


class CredentialWriteError(Exception):
    """A secret could not be sealed (for example the key ring is unusable)."""

    MESSAGE: Final = "The secret could not be encrypted with the configured key ring."

    def __init__(self) -> None:
        super().__init__(self.MESSAGE)


def _check_kind(kind: str) -> None:
    if kind not in _CREDENTIAL_KINDS:
        raise BadRequestError("Unknown credential kind.")


class CredentialService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._repository = CredentialRepository(session)
        self._audit = AuditService(session)

    def _box(self) -> SecretBox:
        return SecretBox(self._settings.key_ring())

    def _seal(
        self, plaintext: str, organization_id: uuid.UUID, kind: str, row_id: uuid.UUID
    ) -> Sealed:
        try:
            return self._box().encrypt(plaintext, build_aad(organization_id, kind, row_id))
        except ConfigError, KeyError, ValueError:
            raise CredentialWriteError from None

    def _open(self, row: Credential) -> str:
        """Decrypt a row. Raises ``UndecryptableError`` on any failure."""
        sealed = Sealed(key_id=row.key_id, nonce=row.nonce, ciphertext=row.ciphertext)
        return self._box().decrypt(sealed, build_aad(row.organization_id, row.kind, row.id))

    def _metadata_for(self, kind: CredentialKind, row: Credential | None) -> CredentialMetadata:
        if row is None:
            return CredentialMetadata(kind=kind, configured=False, status=None, updated_at=None)
        try:
            self._open(row)  # result discarded immediately: only decryptability matters here
            status: Literal["ok", "undecryptable"] = "ok"
        except UndecryptableError:
            status = "undecryptable"
        return CredentialMetadata(
            kind=kind, configured=True, status=status, updated_at=row.updated_at
        )

    def metadata(self, scope: Scope, kind: CredentialKind) -> CredentialMetadata:
        _check_kind(kind)
        return self._metadata_for(kind, self._repository.get(scope.organization_id, kind))

    def put(
        self,
        scope: Scope,
        kind: CredentialKind,
        value: SecretStr,
        request_id: str | None = None,
    ) -> CredentialMetadata:
        """Set or replace a secret. A blank value leaves any stored secret unchanged.

        Raises:
            BadRequestError: unknown kind.
            CredentialWriteError: the secret could not be sealed; nothing is written.
        """
        _check_kind(kind)
        plaintext = value.get_secret_value().strip()
        org_id = scope.organization_id
        if not plaintext:
            return self.metadata(scope, kind)

        row = self._repository.get(org_id, kind, for_update=True)
        if row is None:
            row_id = uuid.uuid7()  # generated first so it can be bound into the AAD
            sealed = self._seal(plaintext, org_id, kind, row_id)
            row = Credential(
                id=row_id,
                organization_id=org_id,
                kind=kind,
                key_id=sealed.key_id,
                nonce=sealed.nonce,
                ciphertext=sealed.ciphertext,
                updated_by=scope.user_id,
            )
            self._repository.add(row)
            action = AuditAction.CREDENTIAL_SET
        else:
            sealed = self._seal(plaintext, org_id, kind, row.id)
            row.key_id = sealed.key_id
            row.nonce = sealed.nonce
            row.ciphertext = sealed.ciphertext
            row.updated_by = scope.user_id
            self._session.flush()
            action = AuditAction.CREDENTIAL_REPLACED
        del plaintext

        self._audit.record(
            organization_id=scope,
            action=action,
            target_type="credential",
            target_id=kind,
            metadata={"kind": kind},
            request_id=request_id,
        )
        self._session.flush()
        _log.info("credential_written", kind=kind, organization_id=str(org_id), action=action.value)
        return CredentialMetadata(
            kind=kind, configured=True, status="ok", updated_at=row.updated_at
        )

    def remove(
        self,
        scope: Scope,
        kind: CredentialKind,
        request_id: str | None = None,
        *,
        reason: str | None = None,
    ) -> None:
        """Delete a stored secret. ``reason`` (non-secret) is recorded in the audit event.

        Raises:
            NotFoundError: no secret of this kind is configured for the organization.
        """
        _check_kind(kind)
        row = self._repository.get(scope.organization_id, kind, for_update=True)
        if row is None:
            raise NotFoundError("Credential is not configured.")
        self._repository.delete(row)
        metadata: dict[str, str] = {"kind": kind}
        if reason is not None:
            metadata["reason"] = reason
        self._audit.record(
            organization_id=scope,
            action=AuditAction.CREDENTIAL_REMOVED,
            target_type="credential",
            target_id=kind,
            metadata=metadata,
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "credential_removed",
            kind=kind,
            organization_id=str(scope.organization_id),
            action=AuditAction.CREDENTIAL_REMOVED.value,
        )

    def reveal_for_internal_use(self, scope: Scope, kind: CredentialKind) -> SecretStr:
        """Decrypt a secret for an outbound client (Phase 2). Never expose through any route.

        Raises:
            NotFoundError: not configured.
            UndecryptableError: stored value cannot be decrypted with the key ring.
        """
        _check_kind(kind)
        row = self._repository.get(scope.organization_id, kind)
        if row is None:
            raise NotFoundError("Credential is not configured.")
        return SecretStr(self._open(row))


@dataclass(frozen=True)
class AIProviderUpdateResult:
    config: AIProviderConfigOut
    key_status: KeyStatus


class AIProviderService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._repository = AIProviderConfigRepository(session)
        self._audit = AuditService(session)

    def get(self, scope: Scope) -> AIProviderConfigOut | None:
        row = self._repository.get(scope.organization_id)
        return None if row is None else AIProviderConfigOut.model_validate(row)

    def update(
        self, scope: Scope, data: AIProviderConfigUpdate, request_id: str | None = None
    ) -> AIProviderUpdateResult:
        """Upsert the provider config, then (optionally) the AI API key in a SAVEPOINT.

        This is the only write path for the AI key alongside config changes: a key failure rolls
        back the key row and its audit event only, and is reported as ``key_status="failed"``.

        The stored key is bound to its destination (review BE-WR-03): when ``provider`` or
        ``base_url`` changes (or no config existed yet, so the key was never bound) and the request
        carries no new key, the stored key is deleted and audited (``key_status="removed"``).
        Otherwise a hijacked session could re-point the key at an attacker host without knowing it.

        Raises:
            BadRequestError: openai_compatible without a base_url.
        """
        if data.provider == "openai_compatible" and not data.base_url:
            raise BadRequestError("base_url is required for openai_compatible providers.")

        row = self._repository.get(scope.organization_id, for_update=True)
        destination_changed = (
            row is None or row.provider != data.provider or row.base_url != data.base_url
        )
        sending_key = data.api_key is not None and bool(data.api_key.get_secret_value().strip())
        if row is None:
            row = AIProviderConfig(
                organization_id=scope.organization_id,
                provider=data.provider,
                model=data.model,
                base_url=data.base_url,
                updated_by=scope.user_id,
            )
            self._repository.add(row)
        else:
            row.provider = data.provider
            row.model = data.model
            row.base_url = data.base_url
            row.updated_by = scope.user_id
            self._session.flush()

        self._audit.record(
            organization_id=scope,
            action=AuditAction.AI_CONFIG_UPDATED,
            target_type="ai_provider_config",
            target_id=str(row.id),
            metadata={
                "provider": data.provider,
                "model": data.model,
                "base_url_set": data.base_url is not None,
            },
            request_id=request_id,
        )
        self._session.flush()
        config = AIProviderConfigOut.model_validate(row)

        key_status: KeyStatus = "unchanged"
        if not sending_key and destination_changed:
            try:
                CredentialService(self._session, self._settings).remove(
                    scope, "ai_api_key", request_id=request_id, reason=AI_DESTINATION_CHANGED
                )
                key_status = "removed"
            except NotFoundError:
                pass  # no stored key: nothing is bound to the old destination
        elif data.api_key is not None and sending_key:
            try:
                with self._session.begin_nested():
                    CredentialService(self._session, self._settings).put(
                        scope, "ai_api_key", data.api_key, request_id=request_id
                    )
                key_status = "saved"
            except (CredentialWriteError, SQLAlchemyError) as exc:
                _log.warning(
                    "ai_api_key_write_failed",
                    organization_id=str(scope.organization_id),
                    error_type=type(exc).__name__,
                )
                key_status = "failed"

        _log.info(
            "ai_config_updated", organization_id=str(scope.organization_id), key_status=key_status
        )
        return AIProviderUpdateResult(config=config, key_status=key_status)


def _canonical_categories(categories: list[ScannerCategory]) -> list[ScannerCategory]:
    chosen = set(categories)
    return [category for category in SCANNER_CATEGORIES if category in chosen]


class ScanningPreferencesService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._repository = ScanningPreferencesRepository(session)
        self._audit = AuditService(session)

    @staticmethod
    def _defaults() -> ScanningPreferencesOut:
        return ScanningPreferencesOut(
            min_severity=DEFAULT_MIN_SEVERITY,
            enabled_categories=list(SCANNER_CATEGORIES),
            excluded_globs=[],
            max_file_size_kb=DEFAULT_MAX_FILE_SIZE_KB,
            customized=False,
            updated_at=None,
        )

    @staticmethod
    def _out(row: ScanningPreferences) -> ScanningPreferencesOut:
        return ScanningPreferencesOut.model_validate(
            {
                "min_severity": row.min_severity,
                "enabled_categories": row.enabled_categories,
                "excluded_globs": row.excluded_globs,
                "max_file_size_kb": row.max_file_size_kb,
                "customized": True,
                "updated_at": row.updated_at,
            }
        )

    def get(self, scope: Scope) -> ScanningPreferencesOut:
        row = self._repository.get(scope.organization_id)
        return self._defaults() if row is None else self._out(row)

    def update(
        self, scope: Scope, data: ScanningPreferencesUpdate, request_id: str | None = None
    ) -> ScanningPreferencesOut:
        row = self._repository.get(scope.organization_id, for_update=True)
        current = self._defaults() if row is None else self._out(row)
        categories = _canonical_categories(data.enabled_categories)
        globs = list(data.excluded_globs)
        changes = {
            "min_severity": data.min_severity != current.min_severity,
            "enabled_categories": categories != _canonical_categories(current.enabled_categories),
            "excluded_globs": globs != current.excluded_globs,
            "max_file_size_kb": data.max_file_size_kb != current.max_file_size_kb,
        }
        changed = sorted(name for name, differs in changes.items() if differs)

        if row is None:
            row = ScanningPreferences(
                organization_id=scope.organization_id,
                min_severity=data.min_severity,
                enabled_categories=categories,
                excluded_globs=globs,
                max_file_size_kb=data.max_file_size_kb,
                updated_by=scope.user_id,
            )
            self._repository.add(row)
        else:
            row.min_severity = data.min_severity
            row.enabled_categories = list(categories)
            row.excluded_globs = globs
            row.max_file_size_kb = data.max_file_size_kb
            row.updated_by = scope.user_id
            self._session.flush()

        self._audit.record(
            organization_id=scope,
            action=AuditAction.SCANNING_PREFERENCES_UPDATED,
            target_type="scanning_preferences",
            target_id=str(row.id),
            metadata={"changed_fields": changed},
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "scanning_preferences_updated",
            organization_id=str(scope.organization_id),
            changed_fields=changed,
        )
        return self._out(row)


class SettingsOverviewService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._credentials = CredentialService(session, settings)
        self._ai = AIProviderService(session, settings)
        self._scanning = ScanningPreferencesService(session, settings)

    def get(self, scope: Scope) -> SettingsOverview:
        return SettingsOverview(
            github=self._credentials.metadata(scope, "github_pat"),
            ai_api_key=self._credentials.metadata(scope, "ai_api_key"),
            ai_provider=self._ai.get(scope),
            scanning=self._scanning.get(scope),
        )
