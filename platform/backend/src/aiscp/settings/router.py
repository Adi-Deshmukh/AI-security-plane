"""``/settings`` routes: write-only credentials, AI provider config, scanning preferences.

Routes only parse, scope, call a service and return a response schema (D-06). Secrets enter
through request bodies and never leave: every response model describes credentials by
``kind``, ``configured``, ``status`` and ``updated_at`` only (D-21, D-24).

Transactions: ``get_db`` commits when the handler returns and rolls back when it raises. The
AI-provider route is the one exception that commits explicitly, because a failed key write must
still persist the provider config before the 400 problem is raised (UI-SPEC amendment 2).
"""

from typing import Annotated, Final

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from aiscp.core.db import get_db
from aiscp.core.errors import BadRequestError, request_id_for
from aiscp.core.routing import protected_router
from aiscp.identity.dependencies import AppSettings, CurrentScope
from aiscp.settings.schemas import (
    AIProviderConfigUpdate,
    CredentialKind,
    CredentialMetadata,
    CredentialPut,
    ScanningPreferencesOut,
    ScanningPreferencesUpdate,
    SettingsOverview,
)
from aiscp.settings.service import (
    AIProviderService,
    CredentialService,
    ScanningPreferencesService,
    SettingsOverviewService,
)

AI_KEY_NOT_SAVED_DETAIL: Final = "AI settings saved, but the API key couldn't be saved."

router = protected_router(prefix="/settings", tags=["settings"])

DbSession = Annotated[Session, Depends(get_db)]


def _request_id(request: Request) -> str:
    return request_id_for(request)


RequestId = Annotated[str, Depends(_request_id)]


@router.get("", response_model=SettingsOverview)
def get_overview(db: DbSession, settings: AppSettings, scope: CurrentScope) -> SettingsOverview:
    """Credential metadata, AI provider config and scanning preferences in one document."""
    return SettingsOverviewService(db, settings).get(scope)


@router.get("/credentials/{kind}", response_model=CredentialMetadata)
def get_credential(
    kind: CredentialKind, db: DbSession, settings: AppSettings, scope: CurrentScope
) -> CredentialMetadata:
    return CredentialService(db, settings).metadata(scope, kind)


@router.put("/credentials/{kind}", response_model=CredentialMetadata)
def put_credential(
    kind: CredentialKind,
    body: CredentialPut,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> CredentialMetadata:
    """Set or replace a secret. A blank value leaves the stored secret unchanged."""
    return CredentialService(db, settings).put(scope, kind, body.value, request_id=request_id)


@router.delete(
    "/credentials/{kind}",
    status_code=204,
    response_class=Response,
    responses={404: {"description": "Credential is not configured"}},
)
def delete_credential(
    kind: CredentialKind,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> Response:
    CredentialService(db, settings).remove(scope, kind, request_id=request_id)
    return Response(status_code=204)


@router.put(
    "/ai-provider",
    response_model=SettingsOverview,
    responses={400: {"description": "Config saved but the API key could not be saved"}},
)
def put_ai_provider(
    body: AIProviderConfigUpdate,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> SettingsOverview:
    """Update the provider config; ``AIProviderService`` alone owns the optional key write."""
    result = AIProviderService(db, settings).update(scope, body, request_id=request_id)
    if result.key_status == "failed":
        db.commit()  # persist the config: get_db rolls back once the handler raises
        raise BadRequestError(AI_KEY_NOT_SAVED_DETAIL, extra={"config_saved": True})
    return SettingsOverviewService(db, settings).get(scope)


@router.get("/scanning", response_model=ScanningPreferencesOut)
def get_scanning(
    db: DbSession, settings: AppSettings, scope: CurrentScope
) -> ScanningPreferencesOut:
    return ScanningPreferencesService(db, settings).get(scope)


@router.put("/scanning", response_model=ScanningPreferencesOut)
def put_scanning(
    body: ScanningPreferencesUpdate,
    db: DbSession,
    settings: AppSettings,
    scope: CurrentScope,
    request_id: RequestId,
) -> ScanningPreferencesOut:
    return ScanningPreferencesService(db, settings).update(scope, body, request_id=request_id)
